"""Pure functions behind the load checks (unit-tested without Snowflake)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

_DT_KEY = re.compile(r"(dt=\d{4}-\d{2}-\d{2}/.+)$")


class Status(StrEnum):
    """Audit verdict. FAILED fails the Airflow run; PASSED, WARNING and NO_DATA succeed."""

    PASSED = "PASSED"
    WARNING = "WARNING"
    FAILED = "FAILED"
    NO_DATA = "NO_DATA"  # no source files under the day's prefix (yet)


class Notify(StrEnum):
    """How loudly to tell people (policy table in the README, "Failures and recovery")."""

    NONE = "NONE"
    WARNING = "WARNING"  # e.g. a few failed files within the tolerated rate: Slack message
    ALERT = "ALERT"  # the run failed
    CRITICAL = "CRITICAL"  # every file of the day failed: likely a systemic problem


_STATUS_RANK = {Status.NO_DATA: 0, Status.PASSED: 0, Status.WARNING: 1, Status.FAILED: 2}
_NOTIFY_RANK = {Notify.NONE: 0, Notify.WARNING: 1, Notify.ALERT: 2, Notify.CRITICAL: 3}


def landing_key(name: str) -> str:
    """Normalise a file name to 'dt=YYYY-MM-DD/<file>'.

    LIST returns full URLs (s3://bucket/events/dt=.../f) while METADATA$FILENAME is relative to the
    stage (dt=.../f); comparing on the dt-relative key makes them match.
    """
    match = _DT_KEY.search(name)
    return match.group(1) if match else name


@dataclass(frozen=True, slots=True)
class ListedFile:
    key: str
    size: int


def parse_list_rows(rows: list[dict[str, Any]]) -> list[ListedFile]:
    """LIST rows as files; "folder" placeholder objects (key ending in /) are not files."""
    return [
        ListedFile(landing_key(str(r["name"])), int(r["size"]))
        for r in rows
        if not str(r["name"]).endswith("/")
    ]


def find_late_files(
    listed_keys: set[str], loaded_keys: set[str], known_missing: set[str]
) -> list[str]:
    """Files of an already-checked day, neither loaded nor known failures: they arrived late.

    Known failures are excluded so a file that is still broken is not re-processed (and re-alerted)
    every day; it stays in UNRESOLVED_LOAD_FAILURES until it is fixed and the day is reprocessed.
    """
    return sorted(listed_keys - loaded_keys - known_missing)


@dataclass(frozen=True, slots=True)
class CopySummary:
    files_loaded: int = 0
    files_partially_loaded: int = 0
    files_failed: int = 0
    rows_loaded: int = 0
    errors_seen: int = 0
    # Every file COPY did not load, as {"file", "error", "line"} (JSON-serialisable for XCom/audit).
    failed_files: list[dict[str, Any]] = field(default_factory=list)


def summarize_copy(rows: list[dict[str, Any]]) -> CopySummary:
    """COPY returns one row per file; with nothing new it returns a single 'status' message row."""
    per_file = [r for r in rows if "file" in r]
    failed_files = [
        {
            "file": landing_key(str(r["file"])),
            "error": r.get("first_error"),
            "line": r.get("first_error_line"),
        }
        for r in per_file
        if r["status"] != "LOADED"
    ]
    return CopySummary(
        files_loaded=sum(r["status"] == "LOADED" for r in per_file),
        files_partially_loaded=sum(r["status"] == "PARTIALLY_LOADED" for r in per_file),
        files_failed=sum(r["status"] == "LOAD_FAILED" for r in per_file),
        rows_loaded=sum(int(r.get("rows_loaded") or 0) for r in per_file),
        errors_seen=sum(int(r.get("errors_seen") or 0) for r in per_file),
        failed_files=failed_files,
    )


@dataclass(frozen=True, slots=True)
class DayStats:
    rows_total: int
    rows_malformed: int
    files_in_table: int
    duplicate_events: int
    late_events: int


@dataclass(slots=True)
class CheckResult:
    status: Status = Status.PASSED
    notify: Notify = Notify.NONE
    messages: list[str] = field(default_factory=list)
    # Every expected file not in the raw table, as {"file", "error"}: recorded even when tolerated;
    # it is what a rerun after remediation must load.
    missing_files: list[dict[str, Any]] = field(default_factory=list)
    files_listed: int = 0
    bytes_listed: int = 0
    failed_bytes: int = 0

    def _raise_to(self, status: Status, notify: Notify, message: str) -> None:
        self.messages.append(f"{status.value}: {message}")
        if _STATUS_RANK[status] > _STATUS_RANK[self.status]:
            self.status = status
        if _NOTIFY_RANK[notify] > _NOTIFY_RANK[self.notify]:
            self.notify = notify

    def warn(self, message: str, notify: Notify = Notify.NONE) -> None:
        self._raise_to(Status.WARNING, notify, message)

    def fail(self, message: str, notify: Notify = Notify.ALERT) -> None:
        self._raise_to(Status.FAILED, notify, message)

    def info(self, message: str) -> None:
        self.messages.append(f"INFO: {message}")

    @property
    def failed_file_count(self) -> int:
        return len(self.missing_files)

    @property
    def failed_file_rate(self) -> float:
        return self.failed_file_count / self.files_listed if self.files_listed else 0.0

    @property
    def failed_byte_rate(self) -> float:
        return self.failed_bytes / self.bytes_listed if self.bytes_listed else 0.0

    @property
    def complete(self) -> bool:
        """Every listed file is in the raw table: only then may downstream consume the day."""
        return self.status in (Status.PASSED, Status.WARNING) and not self.missing_files


def no_data() -> CheckResult:
    """Verdict for a landing day without source files (yet): recorded, not failed."""
    return CheckResult(
        status=Status.NO_DATA, messages=["NO_DATA: no source files under this landing day (yet)"]
    )


def evaluate(
    *,
    listed: list[ListedFile],
    loaded_keys: set[str],
    stats: DayStats,
    copy: CopySummary,
    max_failed_file_rate: float,
    max_malformed_rate: float,
    min_file_bytes: int,
    max_file_bytes: int,
) -> CheckResult:
    if not listed:
        return no_data()
    result = CheckResult(files_listed=len(listed), bytes_listed=sum(f.size for f in listed))

    # Batch-level reconciliation: every file listed in S3 must be in the raw table. Each failure is
    # recorded; a small share is tolerated (WARNING + notification), above it the run fails.
    errors = {f["file"]: f["error"] for f in copy.failed_files}
    result.missing_files = [
        {"file": key, "error": errors.get(key)}
        for key in sorted({f.key for f in listed} - loaded_keys)
    ]
    missing_keys = {m["file"] for m in result.missing_files}
    result.failed_bytes = sum(f.size for f in listed if f.key in missing_keys)
    if result.missing_files:
        failed, rate = result.failed_file_count, result.failed_file_rate
        details = [f"{m['file']} ({m['error'] or 'not loaded'})" for m in result.missing_files]
        summary = (
            f"{failed} of {len(listed)} file(s) not loaded ({rate:.2%}): {details[:5]}; "
            "ask the source owner to regenerate them, replace them in S3, then rerun the day"
        )
        if failed == len(listed):
            result.fail(
                f"{summary}. Every file failed: likely systemic (encoding/format change upstream, "
                "S3 access)",
                notify=Notify.CRITICAL,
            )
        elif rate > max_failed_file_rate:
            result.fail(f"{summary} > threshold {max_failed_file_rate:.2%}")
        else:
            result.warn(
                f"{summary} (within threshold {max_failed_file_rate:.2%})", notify=Notify.WARNING
            )
    if copy.files_partially_loaded:
        # Cannot happen with ON_ERROR = SKIP_FILE; if it does, rows are silently missing: critical.
        result.fail(
            f"COPY partially loaded {copy.files_partially_loaded} file(s): rows are missing; "
            "check ON_ERROR in copy_into.sql",
            notify=Notify.CRITICAL,
        )
    if stats.rows_total == 0:
        result.fail("files listed but no rows in the raw table")

    if stats.rows_total:
        rate = stats.rows_malformed / stats.rows_total
        detail = f"{stats.rows_malformed}/{stats.rows_total} malformed lines ({rate:.2%})"
        if rate > max_malformed_rate:
            result.fail(
                f"{detail} > threshold {max_malformed_rate:.2%}; investigate upstream changes "
                "(new producer version or format?), see LIFECYCLE_EVENTS_LOAD_ERRORS"
            )
        elif stats.rows_malformed:
            result.warn(f"{detail}; kept in raw, see LIFECYCLE_EVENTS_LOAD_ERRORS")

    odd_sizes = [f for f in listed if not min_file_bytes <= f.size <= max_file_bytes]
    if odd_sizes:
        result.warn(
            f"{len(odd_sizes)} file(s) outside {min_file_bytes}-{max_file_bytes} bytes, "
            f"e.g. {[(f.key, f.size) for f in odd_sizes[:3]]}"
        )
    if stats.duplicate_events:
        result.info(f"{stats.duplicate_events} duplicate event(s); kept in raw, dedup in dbt")
    if stats.late_events:
        result.info(f"{stats.late_events} late event(s) (event date before landing date)")
    return result
