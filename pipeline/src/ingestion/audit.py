"""Values for checks/insert_audit.sql (a MERGE keyed by pipeline, landing day and run id).

One builder for every kind of audit row, so a checked day, an empty day (NO_DATA) and an
infrastructure failure all have the same shape.
"""

from __future__ import annotations

import datetime as dt
import json
from typing import Any

from ingestion.checks import CheckResult, CopySummary, DayStats, ListedFile, Notify, Status

NO_STATS = DayStats(
    rows_total=0, rows_malformed=0, files_in_table=0, duplicate_events=0, late_events=0
)


def audit_params(
    *,
    pipeline: str,
    landing_date: str,
    run_id: str,
    result: CheckResult,
    listed: list[ListedFile] | None = None,
    stats: DayStats = NO_STATS,
    copy: CopySummary | None = None,
    min_file_bytes: int = 0,
    max_file_bytes: int = 1 << 62,
    unresolved_failed_files: int = 0,
    oldest_unresolved_failure_at: dt.datetime | None = None,
    copy_query_id: str = "",
) -> dict[str, Any]:
    listed = listed or []
    copy = copy or CopySummary()
    return {
        "pipeline": pipeline,
        "landing_date": landing_date,
        "run_id": run_id,
        "files_listed": len(listed),
        "files_loaded_this_run": copy.files_loaded + copy.files_partially_loaded,
        "files_in_table": stats.files_in_table,
        "files_out_of_size_bounds": sum(
            not min_file_bytes <= f.size <= max_file_bytes for f in listed
        ),
        "rows_total": stats.rows_total,
        "rows_malformed": stats.rows_malformed,
        "duplicate_events": stats.duplicate_events,
        "late_events": stats.late_events,
        "status": result.status.value,
        "messages": " | ".join(result.messages) or "ok",
        "missing_files": json.dumps(result.missing_files),
        "failed_files": result.failed_file_count,
        "failed_file_rate": f"{result.failed_file_rate:.6f}",
        "unresolved_failed_files": unresolved_failed_files,
        "oldest_unresolved_failure_at": (
            oldest_unresolved_failure_at.isoformat() if oldest_unresolved_failure_at else ""
        ),
        "notify_level": result.notify.value,
        "failed_bytes": result.failed_bytes,
        "failed_byte_rate": f"{result.failed_byte_rate:.6f}",
        "is_complete": "TRUE" if result.complete else "FALSE",
        "copy_query_id": copy_query_id,
    }


def infrastructure_failure(task_id: str, error: object) -> CheckResult:
    """Audit verdict for a task that failed after all retries (LIST/COPY/check could not run)."""
    return CheckResult(
        status=Status.FAILED,
        notify=Notify.ALERT,
        messages=[f"FAILED: infrastructure error in {task_id}: {error}"[:2000]],
    )


def asset_extra(landing_date: str, outcome: dict[str, Any]) -> dict[str, Any] | None:
    """Metadata for the downstream asset event, or None when the day is not complete."""
    if not outcome.get("complete"):
        return None
    keys = ("status", "files_listed", "failed_files", "rows_total", "rows_malformed")
    return {"landing_date": landing_date, **{k: outcome[k] for k in keys}}
