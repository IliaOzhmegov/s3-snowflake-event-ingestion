from __future__ import annotations

import datetime as dt

from ingestion.audit import asset_extra, audit_params, infrastructure_failure
from ingestion.checks import CheckResult, CopySummary, DayStats, ListedFile, Status, no_data
from ingestion.sql import render


def _params(**overrides: object) -> dict:
    result = CheckResult(
        status=Status.WARNING,
        files_listed=2,
        bytes_listed=8192,
        failed_bytes=4096,
        missing_files=[{"file": "dt=2026-12-06/b", "error": "Invalid UTF8 in 'x'"}],
    )
    params = audit_params(
        pipeline="events_copy_into",
        landing_date="2026-12-06",
        run_id="scheduled__2026-12-07",
        result=result,
        listed=[ListedFile("dt=2026-12-06/a", 4096), ListedFile("dt=2026-12-06/b", 4096)],
        stats=DayStats(10, 1, 1, 0, 0),
        copy=CopySummary(files_loaded=1, files_failed=1),
        oldest_unresolved_failure_at=dt.datetime(2026, 12, 5, 1, tzinfo=dt.UTC),
        copy_query_id="01b2-q",
    )
    return {**params, **overrides}


def test_audit_params_carry_completeness_metrics() -> None:
    p = _params()
    assert (p["files_listed"], p["failed_files"], p["failed_file_rate"]) == (2, 1, "0.500000")
    assert (p["failed_bytes"], p["failed_byte_rate"], p["is_complete"]) == (
        4096,
        "0.500000",
        "FALSE",
    )
    assert p["oldest_unresolved_failure_at"] == "2026-12-05T01:00:00+00:00"


def test_audit_is_a_merge_keyed_by_run() -> None:
    sql = render("checks/insert_audit.sql", **_params())
    assert sql.startswith("-- One audit row")
    assert "MERGE INTO LOAD_AUDIT AS T" in sql
    for key in ("PIPELINE", "LANDING_DATE", "AIRFLOW_RUN_ID"):
        assert f"T.{key} = S.{key}" in sql  # every key qualified, or Snowflake calls it ambiguous
    assert "WHEN MATCHED THEN" in sql
    assert "WHEN NOT MATCHED THEN INSERT" in sql
    # JSON is embedded as an escaped string literal and parsed in Snowflake.
    assert (
        """PARSE_JSON('[{"file": "dt=2026-12-06/b", "error": "Invalid UTF8 in ''x''"}]')""" in sql
    )


def test_no_data_and_infrastructure_rows_have_the_same_shape() -> None:
    base = {"pipeline": "p", "landing_date": "2026-12-06", "run_id": "r"}
    empty = audit_params(**base, result=no_data())
    broken = audit_params(**base, result=infrastructure_failure("copy_into", TimeoutError("x")))
    assert empty.keys() == broken.keys() == _params().keys()
    assert (empty["status"], empty["is_complete"], empty["files_listed"]) == ("NO_DATA", "FALSE", 0)
    assert broken["status"] == "FAILED"
    assert "copy_into" in broken["messages"]
    assert broken["notify_level"] == "ALERT"


def test_asset_extra_only_for_complete_days() -> None:
    outcome = {
        "complete": True,
        "status": "WARNING",
        "files_listed": 25,
        "failed_files": 0,
        "rows_total": 603,
        "rows_malformed": 3,
    }
    assert asset_extra("2026-12-06", outcome) == {
        "landing_date": "2026-12-06",
        "status": "WARNING",
        "files_listed": 25,
        "failed_files": 0,
        "rows_total": 603,
        "rows_malformed": 3,
    }
    assert asset_extra("2026-12-06", {**outcome, "complete": False}) is None
