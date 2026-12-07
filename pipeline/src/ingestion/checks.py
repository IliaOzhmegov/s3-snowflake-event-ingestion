"""Pure functions behind the load checks (unit-tested without Snowflake)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

_DT_KEY = re.compile(r"(dt=\d{4}-\d{2}-\d{2}/.+)$")


class Status(StrEnum):
    PASSED = "PASSED"
    WARNING = "WARNING"
    FAILED = "FAILED"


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
    return [ListedFile(landing_key(str(r["name"])), int(r["size"])) for r in rows]


@dataclass(frozen=True, slots=True)
class CopySummary:
    files_loaded: int = 0
    files_partially_loaded: int = 0
    files_failed: int = 0
    rows_loaded: int = 0
    errors_seen: int = 0
    first_errors: list[str] = field(default_factory=list)


def summarize_copy(rows: list[dict[str, Any]]) -> CopySummary:
    """COPY returns one row per file; with nothing new it returns a single 'status' message row."""
    per_file = [r for r in rows if "file" in r]
    first_errors = [f"{r['file']}: {r['first_error']}" for r in per_file if r.get("first_error")]
    return CopySummary(
        files_loaded=sum(r["status"] == "LOADED" for r in per_file),
        files_partially_loaded=sum(r["status"] == "PARTIALLY_LOADED" for r in per_file),
        files_failed=sum(r["status"] == "LOAD_FAILED" for r in per_file),
        rows_loaded=sum(int(r.get("rows_loaded") or 0) for r in per_file),
        errors_seen=sum(int(r.get("errors_seen") or 0) for r in per_file),
        first_errors=first_errors[:5],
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
    messages: list[str] = field(default_factory=list)

    def warn(self, message: str) -> None:
        self.messages.append(f"WARNING: {message}")
        if self.status is Status.PASSED:
            self.status = Status.WARNING

    def fail(self, message: str) -> None:
        self.messages.append(f"FAILED: {message}")
        self.status = Status.FAILED

    def info(self, message: str) -> None:
        self.messages.append(f"INFO: {message}")


def evaluate(
    *,
    listed: list[ListedFile],
    loaded_keys: set[str],
    stats: DayStats,
    copy: CopySummary,
    max_malformed_rate: float,
    min_file_bytes: int,
    max_file_bytes: int,
) -> CheckResult:
    result = CheckResult()

    missing = sorted({f.key for f in listed} - loaded_keys)
    if missing:
        result.fail(f"{len(missing)} listed file(s) not in the raw table, e.g. {missing[:3]}")
    if copy.files_failed or copy.files_partially_loaded:
        result.fail(
            f"COPY: {copy.files_failed} file(s) failed, {copy.files_partially_loaded} partially "
            f"loaded; first errors: {copy.first_errors}"
        )
    if listed and stats.rows_total == 0:
        result.fail("files listed but no rows in the raw table")

    if stats.rows_total:
        rate = stats.rows_malformed / stats.rows_total
        detail = f"{stats.rows_malformed}/{stats.rows_total} malformed lines ({rate:.2%})"
        if rate > max_malformed_rate:
            result.fail(f"{detail} > threshold {max_malformed_rate:.2%}")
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
