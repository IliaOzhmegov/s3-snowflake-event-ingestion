"""Which landing day (dt=) a DAG run processes."""

from __future__ import annotations

import datetime as dt


def resolve_landing_date(
    param: str | None,
    data_interval_start: dt.datetime | None,
    now: dt.datetime | None = None,
) -> str:
    """Explicit param (manual reruns/backfills) > scheduled data interval > yesterday (UTC).

    Scheduled runs cover [D 01:00, D+1 01:00) UTC, so the run that starts after day D is complete
    processes dt=D. Airflow 3 manual runs may have no data interval: they default to yesterday.
    """
    if param:
        return dt.date.fromisoformat(param).isoformat()
    if data_interval_start is not None:
        return data_interval_start.astimezone(dt.UTC).date().isoformat()
    now = now or dt.datetime.now(dt.UTC)
    return (now.date() - dt.timedelta(days=1)).isoformat()


def default_start_date(configured: str | None, now: dt.datetime | None = None) -> dt.datetime:
    """Catch-up start: INGESTION_START_DATE if set, else 3 days ago (UTC midnight).

    3 days matches what the generator writes by default, so a fresh setup loads exactly those days
    instead of one empty run per day since a fixed date. It moves once a day (not per parse), and
    days already run are kept.
    """
    if configured and configured.strip():
        return dt.datetime.fromisoformat(configured.strip()).replace(tzinfo=dt.UTC)
    today = (now or dt.datetime.now(dt.UTC)).date()
    return dt.datetime.combine(today - dt.timedelta(days=3), dt.time(), tzinfo=dt.UTC)
