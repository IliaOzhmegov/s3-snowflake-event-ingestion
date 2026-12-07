"""Incremental S3 -> Snowflake load of operational events with COPY INTO (ADR 0004, 0007, 0021).

Replaces the legacy "scan the whole bucket, overwrite the table" job:
  - each run reads ONE landing-day prefix s3://<bucket>/events/dt=<landing_date>/ (no bucket scan)
  - COPY INTO appends; Snowflake's load metadata skips already-loaded files (idempotent reruns)
  - every line is kept, malformed JSON included (nothing silently lost)
  - checks compare S3 vs table, measure malformed/duplicate/late events, write LOAD_AUDIT

Airflow only talks to Snowflake; S3 is reached via the stage's storage integration (no AWS keys).
"""

from __future__ import annotations

import logging
import os
from dataclasses import asdict

import pendulum
from airflow.providers.snowflake.hooks.snowflake import SnowflakeHook
from airflow.sdk import Param, dag, get_current_context, task
from airflow.sdk.exceptions import AirflowFailException, AirflowSkipException
from airflow.timetables.interval import CronDataIntervalTimetable

from ingestion.checks import (
    CopySummary,
    DayStats,
    Status,
    evaluate,
    landing_key,
    parse_list_rows,
    summarize_copy,
)
from ingestion.config import Settings
from ingestion.dates import resolve_landing_date
from ingestion.snowflake import query_dicts
from ingestion.sql import ddl_statements, render

log = logging.getLogger(__name__)

PIPELINE = "events_copy_into"
START_DATE = pendulum.parse(os.environ.get("INGESTION_START_DATE", "2026-12-01"), tz="UTC")


def _hook(landing_date: str) -> SnowflakeHook:
    settings = Settings.from_env()
    # QUERY_TAG makes every statement of a run findable in Snowflake's QUERY_HISTORY.
    return SnowflakeHook(
        snowflake_conn_id=settings.snowflake_conn_id,
        session_parameters={"QUERY_TAG": f"airflow:{PIPELINE}:{landing_date}"},
    )


@dag(
    dag_id=PIPELINE,
    description="Incremental COPY INTO of one landing day of operational events into GROVER_RAW",
    schedule=CronDataIntervalTimetable("0 1 * * *", timezone="UTC"),
    start_date=START_DATE,
    catchup=True,
    max_active_runs=3,
    default_args={"retries": 2, "retry_delay": pendulum.duration(minutes=2)},
    params={
        "landing_date": Param(
            None,
            type=["null", "string"],
            format="date",
            description="Optional YYYY-MM-DD to (re)load one landing day; default: the run's day.",
        )
    },
    tags=["ingestion", "snowflake", "s3", "copy_into"],
    doc_md=__doc__,
)
def events_copy_into() -> None:
    @task
    def resolve_date() -> str:
        context = get_current_context()
        landing_date = resolve_landing_date(
            context["params"].get("landing_date"), context.get("data_interval_start")
        )
        log.info("processing landing day dt=%s", landing_date)
        return landing_date

    @task
    def ensure_objects(landing_date: str) -> None:
        """Idempotent DDL: file format, stage, raw table, errors view, audit table."""
        settings = Settings.from_env()
        if not settings.stage_url:
            raise AirflowFailException("INGESTION_STAGE_URL is not set (s3://<bucket>/events/)")
        statements = ddl_statements(
            stage_url=settings.stage_url, storage_integration=settings.storage_integration
        )
        _hook(landing_date).run(statements)

    @task(show_return_value_in_logs=False)
    def list_landing_files(landing_date: str) -> list[dict]:
        """Skip (not fail) when the day has no files, e.g. a quiet day or a backfill gap."""
        rows = query_dicts(
            _hook(landing_date), render("load/list_landing_files.sql", landing_date=landing_date)
        )
        files = parse_list_rows(rows)
        if not files:
            raise AirflowSkipException(f"no files under dt={landing_date}/ - nothing to load")
        log.info("dt=%s: %d files, %d bytes", landing_date, len(files), sum(f.size for f in files))
        return [asdict(f) for f in files]

    @task
    def copy_into(landing_date: str) -> dict:
        run_id = get_current_context()["run_id"]
        rows = query_dicts(
            _hook(landing_date),
            render("load/copy_into.sql", landing_date=landing_date, run_id=run_id),
        )
        summary = summarize_copy(rows)
        log.info("COPY dt=%s: %s", landing_date, summary)
        return asdict(summary)

    @task
    def check_and_audit(landing_date: str, files: list[dict], copy: dict) -> None:
        settings = Settings.from_env()
        hook = _hook(landing_date)
        stats_row = query_dicts(hook, render("checks/day_stats.sql", landing_date=landing_date))[0]
        stats = DayStats(**{k: int(v or 0) for k, v in stats_row.items()})
        loaded = {
            landing_key(r["file_name"])
            for r in query_dicts(hook, render("checks/loaded_files.sql", landing_date=landing_date))
        }
        listed = parse_list_rows([{"name": f["key"], "size": f["size"]} for f in files])
        copy_summary = CopySummary(**copy)
        result = evaluate(
            listed=listed,
            loaded_keys=loaded,
            stats=stats,
            copy=copy_summary,
            max_malformed_rate=settings.max_malformed_rate,
            min_file_bytes=settings.min_file_bytes,
            max_file_bytes=settings.max_file_bytes,
        )
        for message in result.messages:
            log.info(message)

        hook.run(
            render(
                "checks/insert_audit.sql",
                pipeline=PIPELINE,
                landing_date=landing_date,
                run_id=get_current_context()["run_id"],
                files_listed=len(listed),
                files_loaded_this_run=(
                    copy_summary.files_loaded + copy_summary.files_partially_loaded
                ),
                files_in_table=stats.files_in_table,
                files_out_of_size_bounds=sum(
                    not settings.min_file_bytes <= f.size <= settings.max_file_bytes for f in listed
                ),
                rows_total=stats.rows_total,
                rows_malformed=stats.rows_malformed,
                duplicate_events=stats.duplicate_events,
                late_events=stats.late_events,
                status=result.status.value,
                messages=" | ".join(result.messages) or "ok",
            )
        )
        if result.status is Status.FAILED:
            raise AirflowFailException("; ".join(m for m in result.messages if "FAILED" in m))

    landing_date = resolve_date()
    files = list_landing_files(landing_date)
    copied = copy_into(landing_date)
    ensure_objects(landing_date) >> files >> copied
    check_and_audit(landing_date, files, copied)


events_copy_into()
