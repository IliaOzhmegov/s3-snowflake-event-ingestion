"""Incremental S3 -> Snowflake load of operational events with COPY INTO.

Design: ADR 0004, 0007, 0021, 0022.

Replaces the legacy "scan the whole bucket, overwrite the table" job:
  - each run reads ONE landing-day prefix s3://<bucket>/events/dt=<landing_date>/ (no bucket scan)
  - COPY INTO appends, one file at a time atomically (SKIP_FILE); Snowflake's load metadata skips
    files already loaded (idempotent reruns)
  - every line is kept, malformed JSON included (nothing silently lost)
  - checks compare S3 vs table, apply the failed-file / malformed-line thresholds, write LOAD_AUDIT
  - a lookback re-checks the previous days and reprocesses any day that received late files

Airflow only talks to Snowflake; S3 is reached via the stage's storage integration (no AWS keys).
"""

from __future__ import annotations

import json
import logging
import os
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict
from typing import Any

import pendulum
from airflow.providers.snowflake.hooks.snowflake import SnowflakeHook
from airflow.providers.standard.operators.trigger_dagrun import TriggerDagRunOperator
from airflow.sdk import Asset, Param, dag, get_current_context, task
from airflow.sdk.exceptions import AirflowFailException, AirflowSkipException
from airflow.timetables.interval import CronDataIntervalTimetable

from ingestion.alerts import notify, task_failure_lines
from ingestion.audit import asset_extra, audit_params, infrastructure_failure
from ingestion.checks import (
    CopySummary,
    DayStats,
    Notify,
    Status,
    evaluate,
    find_late_files,
    landing_key,
    no_data,
    parse_list_rows,
    summarize_copy,
)
from ingestion.config import Settings
from ingestion.dates import default_start_date, resolve_landing_date
from ingestion.errors import DETERMINISTIC_HINT, PERMISSION_HINT, ErrorKind, classify
from ingestion.snowflake import query_dicts, query_dicts_with_id
from ingestion.sql import ddl_statements, render

log = logging.getLogger(__name__)

PIPELINE = "events_copy_into"
# Every task finishes in seconds (hundreds of 2-16 KiB files a day): a hung one is failed, retried.
TASK_TIMEOUT = pendulum.duration(minutes=10)
STATEMENT_TIMEOUT_SECONDS = 9 * 60

# Emitted only for a complete day (every listed file loaded, checks not failed): downstream DAGs
# (e.g. dbt) scheduled on this asset never see a partial day. The event's extra carries the status.
RAW_EVENTS_COMPLETE = Asset("grover_raw.operational_events.lifecycle_events_copy")
# A final failure of these tasks leaves the day unchecked: record it in LOAD_AUDIT as well.
_DAY_PATH_TASKS = {"ensure_objects", "list_landing_files", "copy_into", "check_and_audit"}


class ChecksFailed(AirflowFailException):
    """The day failed its checks; check_and_audit already recorded and notified it."""


def _hook(landing_date: str) -> SnowflakeHook:
    settings = Settings.from_env()
    # QUERY_TAG makes every statement of a run findable in Snowflake's QUERY_HISTORY.
    return SnowflakeHook(
        snowflake_conn_id=settings.snowflake_conn_id,
        session_parameters={
            "QUERY_TAG": f"airflow:{PIPELINE}:{landing_date}",
            # Snowflake cancels a statement before Airflow's task timeout kills the task, so no
            # query keeps running (and billing) after the task is gone.
            "STATEMENT_TIMEOUT_IN_SECONDS": STATEMENT_TIMEOUT_SECONDS,
        },
    )


def _write_audit(hook: SnowflakeHook, **params: Any) -> None:
    """MERGE keyed by (pipeline, day, run id): a retried task updates its run's row."""
    hook.run(render("checks/insert_audit.sql", **params))


def _on_task_failure(context: dict) -> None:
    """After the last retry: alert, and record the unchecked day in LOAD_AUDIT (best effort)."""
    exception = context.get("exception")
    if isinstance(exception, ChecksFailed):
        return  # check_and_audit already wrote the audit row and notified
    settings = Settings.from_env()
    notify(
        Notify.ALERT, f"{PIPELINE} failed", task_failure_lines(context), settings.slack_webhook_url
    )
    ti = context.get("task_instance") or context.get("ti")
    task_id = getattr(ti, "task_id", "")
    if task_id not in _DAY_PATH_TASKS:
        return  # e.g. the lookback: day D itself is unaffected
    try:
        landing_date = ti.xcom_pull(task_ids="resolve_date")
        if landing_date:
            _write_audit(
                _hook(landing_date),
                **audit_params(
                    pipeline=PIPELINE,
                    landing_date=landing_date,
                    run_id=str(context.get("run_id")),
                    result=infrastructure_failure(task_id, exception),
                ),
            )
    except Exception:  # Snowflake may be the thing that is down; the alert above already went out
        log.exception("could not record the failure in LOAD_AUDIT")


START_DATE = pendulum.instance(default_start_date(os.environ.get("INGESTION_START_DATE")))


@contextmanager
def snowflake_step(step: str) -> Iterator[None]:
    """Transient errors propagate (Airflow retries); errors a retry cannot fix fail fast."""
    try:
        yield
    except Exception as exc:
        kind = classify(exc)
        if kind is ErrorKind.PERMISSION:
            raise AirflowFailException(f"{step}: {exc} -> {PERMISSION_HINT}") from exc
        if kind is ErrorKind.DETERMINISTIC:
            raise AirflowFailException(f"{step}: {exc} -> {DETERMINISTIC_HINT}") from exc
        raise


@dag(
    dag_id=PIPELINE,
    description="Incremental COPY INTO of one landing day of operational events into GROVER_RAW",
    schedule=CronDataIntervalTimetable("0 1 * * *", timezone="UTC"),
    start_date=START_DATE,
    catchup=True,
    # One landing day at a time: catch-up runs in order, and a day's lookback never races the run
    # of the previous day; triggered late__/reprocess__ runs simply queue.
    max_active_runs=1,
    default_args={
        "retries": 2,
        "retry_delay": pendulum.duration(minutes=2),
        "execution_timeout": TASK_TIMEOUT,
        "on_failure_callback": _on_task_failure,
    },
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
        with snowflake_step("ensure_objects"):
            _hook(landing_date).run(statements)

    @task(show_return_value_in_logs=False)
    def list_landing_files(landing_date: str) -> list[dict]:
        """An empty day is recorded as NO_DATA and skipped (not failed); late files are picked up
        by a later run's lookback."""
        hook = _hook(landing_date)
        with snowflake_step("list_landing_files"):
            sql = render("load/list_landing_files.sql", landing_date=landing_date)
            rows = query_dicts(hook, sql)
        files = parse_list_rows(rows)
        if not files:
            with snowflake_step("list_landing_files"):
                _write_audit(
                    hook,
                    **audit_params(
                        pipeline=PIPELINE,
                        landing_date=landing_date,
                        run_id=get_current_context()["run_id"],
                        result=no_data(),
                    ),
                )
            raise AirflowSkipException(f"NO_DATA: no files under dt={landing_date}/")
        log.info("dt=%s: %d files, %d bytes", landing_date, len(files), sum(f.size for f in files))
        return [asdict(f) for f in files]

    @task
    def copy_into(landing_date: str) -> dict:
        run_id = get_current_context()["run_id"]
        with snowflake_step("copy_into"):
            rows, query_id = query_dicts_with_id(
                _hook(landing_date),
                render("load/copy_into.sql", landing_date=landing_date, run_id=run_id),
            )
        summary = summarize_copy(rows)
        log.info("COPY dt=%s (query %s): %s", landing_date, query_id, summary)
        for failed in summary.failed_files:
            log.warning(
                "COPY skipped %s: %s (line %s)", failed["file"], failed["error"], failed["line"]
            )
        return {"summary": asdict(summary), "query_id": query_id}

    @task
    def check_and_audit(landing_date: str, files: list[dict], copy: dict) -> dict:
        """Batch-level reconciliation of S3 vs the raw table; returns the day's outcome.

        Records every failed file, notifies at the level the checks decide (one message per run)
        and fails the run above the tolerated failed-file rate.
        """
        settings = Settings.from_env()
        hook = _hook(landing_date)
        with snowflake_step("check_and_audit"):
            stats_row = query_dicts(
                hook, render("checks/day_stats.sql", landing_date=landing_date)
            )[0]
            loaded_rows = query_dicts(
                hook, render("checks/loaded_files.sql", landing_date=landing_date)
            )
            unresolved = query_dicts(
                hook,
                render(
                    "checks/unresolved_failures.sql", pipeline=PIPELINE, landing_date=landing_date
                ),
            )[0]
        stats = DayStats(**{k: int(v or 0) for k, v in stats_row.items()})
        loaded = {landing_key(r["file_name"]) for r in loaded_rows}
        listed = parse_list_rows([{"name": f["key"], "size": f["size"]} for f in files])
        copy_summary = CopySummary(**copy["summary"])
        result = evaluate(
            listed=listed,
            loaded_keys=loaded,
            stats=stats,
            copy=copy_summary,
            max_failed_file_rate=settings.max_failed_file_rate,
            max_malformed_rate=settings.max_malformed_rate,
            min_file_bytes=settings.min_file_bytes,
            max_file_bytes=settings.max_file_bytes,
        )
        for message in result.messages:
            log.info(message)
        unresolved_files = int(unresolved["unresolved_failed_files"] or 0)
        oldest = unresolved["oldest_unresolved_failure_at"]

        with snowflake_step("check_and_audit"):
            _write_audit(
                hook,
                **audit_params(
                    pipeline=PIPELINE,
                    landing_date=landing_date,
                    run_id=get_current_context()["run_id"],
                    result=result,
                    listed=listed,
                    stats=stats,
                    copy=copy_summary,
                    min_file_bytes=settings.min_file_bytes,
                    max_file_bytes=settings.max_file_bytes,
                    unresolved_failed_files=unresolved_files,
                    oldest_unresolved_failure_at=oldest,
                    copy_query_id=copy["query_id"],
                ),
            )

        lines = [m for m in result.messages if not m.startswith("INFO")]
        if unresolved_files:
            age = pendulum.now("UTC") - pendulum.instance(oldest)
            lines.append(
                f"{unresolved_files} file(s) from other days still unresolved, oldest failing for "
                f"{age.in_words()} (view UNRESOLVED_LOAD_FAILURES)"
            )
        notify(
            result.notify,
            f"{PIPELINE} dt={landing_date}: {result.status.value}",
            lines,
            settings.slack_webhook_url,
        )
        if result.status is Status.FAILED:
            # No retries (it needs remediation); already notified, so the callback stays quiet.
            raise ChecksFailed("; ".join(m for m in result.messages if m.startswith("FAILED")))
        return {
            "complete": result.complete,
            "status": result.status.value,
            "files_listed": result.files_listed,
            "failed_files": result.failed_file_count,
            "rows_total": stats.rows_total,
            "rows_malformed": stats.rows_malformed,
        }

    @task(outlets=[RAW_EVENTS_COMPLETE])
    def publish_complete_day(landing_date: str, outcome: dict) -> None:
        """Emit the asset only for a complete day: downstream (e.g. dbt) never sees a partial day.

        A day with tolerated failed files passes its checks (WARNING) but is not complete; this
        task is then skipped, so the run still succeeds without triggering downstream. The event's
        extra tells consumers whether the complete day was PASSED or WARNING (quality issues).
        """
        extra = asset_extra(landing_date, outcome)
        if extra is None:
            raise AirflowSkipException(f"dt={landing_date} is incomplete: downstream not triggered")
        get_current_context()["outlet_events"][RAW_EVENTS_COMPLETE].extra = extra

    @task
    def find_late_days(landing_date: str) -> list[dict]:
        """Earlier, already-checked days with new files that are neither loaded nor known failures.

        Days without an audit row are left to their own run (no race during catch-up); known
        failures stay in UNRESOLVED_LOAD_FAILURES instead of being retried and re-alerted daily.
        """
        settings = Settings.from_env()
        if not settings.lookback_days:
            return []
        hook = _hook(landing_date)
        from_date = (
            pendulum.parse(landing_date).subtract(days=settings.lookback_days).to_date_string()
        )
        with snowflake_step("find_late_days"):
            checked = query_dicts(
                hook,
                render(
                    "checks/latest_audit.sql",
                    pipeline=PIPELINE,
                    from_date=from_date,
                    landing_date=landing_date,
                ),
            )
            late_days = []
            for row in checked:
                day = str(row["landing_date"])
                listed = parse_list_rows(
                    query_dicts(hook, render("load/list_landing_files.sql", landing_date=day))
                )
                loaded = {
                    landing_key(r["file_name"])
                    for r in query_dicts(hook, render("checks/loaded_files.sql", landing_date=day))
                }
                known = {m["file"] for m in _json_list(row["missing_files"])}
                late = find_late_files({f.key for f in listed}, loaded, known)
                if late:
                    log.info("dt=%s: %d late file(s), e.g. %s", day, len(late), late[:3])
                    late_days.append(
                        {
                            "trigger_run_id": f"late__{day}__{pendulum.now('UTC'):%Y%m%dT%H%M%SZ}",
                            "conf": {"landing_date": day},
                        }
                    )
        return late_days

    # Late days are reprocessed by the same, normal path (a run with the landing_date param).
    reprocess_late_days = TriggerDagRunOperator.partial(
        task_id="reprocess_late_days", trigger_dag_id=PIPELINE
    )

    landing_date = resolve_date()
    objects = ensure_objects(landing_date)
    files = list_landing_files(landing_date)
    copied = copy_into(landing_date)
    objects >> files >> copied
    outcome = check_and_audit(landing_date, files, copied)
    publish_complete_day(landing_date, outcome)
    late_days = find_late_days(landing_date)
    objects >> late_days
    reprocess_late_days.expand_kwargs(late_days)


def _json_list(value: Any) -> list[dict]:
    """ARRAY columns come back from the connector as JSON text."""
    if value is None:
        return []
    return json.loads(value) if isinstance(value, str) else list(value)


events_copy_into()
