"""Real S3 + Snowflake: one corrupted file must not stop the other files of the day from loading.

Run with `task test:integration` after the setup steps (bucket, Snowflake objects and the storage
integration exist; `.env` is filled in). It uses the same SQL as the DAG and touches nothing shared:

- three files with a unique name in a far-past landing day (dt=2000-01-01/it-<uuid>-*), then deleted
- loaded into a TEMPORARY copy of the raw table (dropped with the session), not into the real one
"""

from __future__ import annotations

import os
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from ingestion.audit import audit_params
from ingestion.checks import (
    CheckResult,
    CopySummary,
    DayStats,
    ListedFile,
    Notify,
    Status,
    evaluate,
    landing_key,
    summarize_copy,
)
from ingestion.sql import ddl_statements, render

pytestmark = pytest.mark.integration

REPO_ROOT = Path(__file__).resolve().parents[3]
LANDING_DATE = "2000-01-01"
REQUIRED = [
    "S3_BUCKET",
    "SNOWFLAKE_ORGANIZATION_NAME",
    "SNOWFLAKE_ACCOUNT_NAME",
    "AIRFLOW_SF_USER",
    "AIRFLOW_SF_ROLE",
    "AIRFLOW_SF_WAREHOUSE",
    "AIRFLOW_SF_DATABASE",
    "AIRFLOW_SF_SCHEMA",
    "AIRFLOW_SF_PRIVATE_KEY_PATH",
]

GOOD = b'{"event_id": "%s-%d", "event_type": "order_placed", "event_ts": "2000-01-01T10:00:00Z"}\n'
MALFORMED = b'{"event_id": "broken", not json\n'
# Invalid UTF-8 bytes: Snowflake cannot read this file at all (not just a malformed JSON line).
CORRUPT = b'{"event_id": "ok"}\n\xff\xfe\xfa not utf-8\n'


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, "").strip() or default


@pytest.fixture(scope="module")
def run() -> str:
    missing = [name for name in REQUIRED if not _env(name)]
    if missing:
        pytest.skip(f"set {', '.join(missing)} (run via `task test:integration`)")
    return uuid.uuid4().hex[:12]


@pytest.fixture(scope="module")
def s3(run: str) -> Iterator[Any]:
    import boto3

    client = boto3.client("s3")
    yield client
    prefix = f"{_env('S3_PREFIX', 'events')}/dt={LANDING_DATE}/it-{run}-"
    listed = client.list_objects_v2(Bucket=_env("S3_BUCKET"), Prefix=prefix).get("Contents", [])
    for obj in listed:  # only the objects this test created
        client.delete_object(Bucket=_env("S3_BUCKET"), Key=obj["Key"])


@pytest.fixture(scope="module")
def cursor(run: str) -> Iterator[Any]:
    import snowflake.connector
    from snowflake.connector import DictCursor

    key_path = Path(_env("AIRFLOW_SF_PRIVATE_KEY_PATH"))
    conn = snowflake.connector.connect(
        account=f"{_env('SNOWFLAKE_ORGANIZATION_NAME')}-{_env('SNOWFLAKE_ACCOUNT_NAME')}",
        user=_env("AIRFLOW_SF_USER"),
        authenticator="SNOWFLAKE_JWT",
        private_key_file=str(key_path if key_path.is_absolute() else REPO_ROOT / key_path),
        role=_env("AIRFLOW_SF_ROLE"),
        warehouse=_env("AIRFLOW_SF_WAREHOUSE"),
        database=_env("AIRFLOW_SF_DATABASE"),
        schema=_env("AIRFLOW_SF_SCHEMA"),
        session_parameters={"QUERY_TAG": f"integration-test:{run}"},
    )
    with conn, conn.cursor(DictCursor) as cur:
        yield cur


def _put(s3: Any, run: str, name: str, body: bytes) -> str:
    key = f"{_env('S3_PREFIX', 'events')}/dt={LANDING_DATE}/it-{run}-{name}"
    s3.put_object(Bucket=_env("S3_BUCKET"), Key=key, Body=body)
    return landing_key(key)


def _copy(cursor: Any, table: str, run: str) -> list[dict[str, Any]]:
    """The DAG's COPY statement, pointed at the temporary table; only this run's result rows."""
    sql = render("load/copy_into.sql", landing_date=LANDING_DATE, run_id=f"it-{run}")
    cursor.execute(sql.replace("COPY INTO LIFECYCLE_EVENTS_COPY", f"COPY INTO {table}", 1))
    rows = [{k.lower(): v for k, v in r.items()} for r in cursor.fetchall()]
    return [r for r in rows if f"it-{run}-" in str(r.get("file", ""))]


def _loaded(cursor: Any, table: str) -> dict[str, int]:
    cursor.execute(f"SELECT _FILE_NAME AS F, COUNT(*) AS N FROM {table} GROUP BY 1")
    return {landing_key(r["F"]): r["N"] for r in cursor.fetchall()}


def test_corrupt_file_is_skipped_whole_and_reloaded_after_remediation(
    run: str, s3: Any, cursor: Any
) -> None:
    stage_url = f"s3://{_env('S3_BUCKET')}/{_env('S3_PREFIX', 'events')}/"
    integration = _env("INGESTION_STORAGE_INTEGRATION", "GROVER_RAW_S3_INTEGRATION")
    for statement in ddl_statements(stage_url=stage_url, storage_integration=integration):
        cursor.execute(statement)  # same idempotent DDL as the DAG's ensure_objects
    table = f"IT_EVENTS_{run.upper()}"
    cursor.execute(f"CREATE TEMPORARY TABLE {table} LIKE LIFECYCLE_EVENTS_COPY")

    good_1 = _put(
        s3, run, "good-1", GOOD % (run.encode(), 1) + MALFORMED + GOOD % (run.encode(), 2)
    )
    good_2 = _put(s3, run, "good-2", GOOD % (run.encode(), 3))
    corrupt = _put(s3, run, "corrupt", CORRUPT)
    listed = [good_1, good_2, corrupt]

    # 1. First load: the good files load completely, the corrupt one is skipped whole.
    first = _copy(cursor, table, run)
    status = {landing_key(r["file"]): r["status"] for r in first}
    assert status == {good_1: "LOADED", good_2: "LOADED", corrupt: "LOAD_FAILED"}
    assert _loaded(cursor, table) == {good_1: 3, good_2: 1}  # nothing from the corrupt file

    # Malformed JSON is not a file error: the line is kept as delivered, with PAYLOAD NULL.
    cursor.execute(
        f"SELECT RAW_LINE AS R, _FILE_ROW_NUMBER AS N FROM {table} WHERE PAYLOAD IS NULL"
    )
    assert [(r["R"], r["N"]) for r in cursor.fetchall()] == [(MALFORMED.decode().strip(), 2)]

    summary = summarize_copy(first)
    assert [f["file"] for f in summary.failed_files] == [corrupt]
    assert summary.failed_files[0]["error"]  # Snowflake's reason, kept for the audit row

    check = _evaluate(listed, set(_loaded(cursor, table)), summary)
    assert check.status is Status.FAILED  # 1 of 3 files > the default 1 % tolerance
    assert check.complete is False
    assert [m["file"] for m in check.missing_files] == [corrupt]

    # 2. Remediation: the source re-delivers the file under the same name; rerun the day.
    _put(s3, run, "corrupt", GOOD % (run.encode(), 4))
    second = _copy(cursor, table, run)
    assert {landing_key(r["file"]): r["status"] for r in second} == {corrupt: "LOADED"}
    assert _loaded(cursor, table) == {good_1: 3, good_2: 1, corrupt: 1}  # good files not reloaded

    check = _evaluate(listed, set(_loaded(cursor, table)), summarize_copy(second))
    assert check.status is Status.PASSED
    assert check.complete is True


def _evaluate(listed: list[str], loaded: set[str], copy: CopySummary) -> Any:
    return evaluate(
        listed=[ListedFile(key, 4096) for key in listed],
        loaded_keys=loaded,
        stats=DayStats(
            rows_total=len(loaded),
            rows_malformed=0,
            files_in_table=len(loaded),
            duplicate_events=0,
            late_events=0,
        ),
        copy=copy,
        max_failed_file_rate=0.01,
        max_malformed_rate=0.05,
        min_file_bytes=0,
        max_file_bytes=1 << 20,
    )


def test_audit_merge_is_retry_safe_and_lookback_sql_runs(run: str, cursor: Any) -> None:
    """The DAG's audit MERGE (twice, as a retry would) and its read queries, in Snowflake."""
    cursor.execute(
        render("checks/unresolved_failures.sql", pipeline="it", landing_date=LANDING_DATE)
    )
    unresolved = {k.lower(): v for k, v in cursor.fetchone().items()}
    assert set(unresolved) == {"unresolved_failed_files", "oldest_unresolved_failure_at"}
    cursor.execute(
        render(
            "checks/latest_audit.sql",
            pipeline="it",
            from_date="1999-12-30",
            landing_date=LANDING_DATE,
        )
    )
    cursor.fetchall()  # compiles and runs against the real LOAD_AUDIT

    table = f"IT_AUDIT_{run.upper()}"
    cursor.execute(f"CREATE TEMPORARY TABLE {table} LIKE LOAD_AUDIT")
    listed = [ListedFile("dt=2000-01-01/a", 4096), ListedFile("dt=2000-01-01/x", 4096)]
    failed = CheckResult(
        status=Status.FAILED,
        notify=Notify.ALERT,
        files_listed=2,
        bytes_listed=8192,
        failed_bytes=4096,
        missing_files=[{"file": "dt=2000-01-01/x", "error": "Invalid UTF8 in 'x'"}],
        messages=["FAILED: 1 of 2 file(s) not loaded"],
    )
    base = {"pipeline": "it", "landing_date": LANDING_DATE, "run_id": f"it-{run}"}

    def merge(result: CheckResult, query_id: str) -> None:
        params = audit_params(**base, result=result, listed=listed, copy_query_id=query_id)
        sql = render("checks/insert_audit.sql", **params)
        cursor.execute(sql.replace("LOAD_AUDIT", table, 1))

    merge(failed, "q-1")
    merge(CheckResult(status=Status.PASSED, files_listed=2, bytes_listed=8192), "")  # the retry
    cursor.execute(
        f"SELECT STATUS AS S, IS_COMPLETE AS C, FAILED_BYTES AS B, COPY_QUERY_ID AS Q, "
        f"ARRAY_SIZE(MISSING_FILES) AS M FROM {table}"
    )
    rows = cursor.fetchall()
    assert len(rows) == 1  # one row per run, updated by the retry
    assert (rows[0]["S"], rows[0]["C"], rows[0]["B"], rows[0]["Q"], rows[0]["M"]) == (
        "PASSED",
        True,
        0,
        "q-1",  # an empty query id on retry keeps the first one
        0,
    )
