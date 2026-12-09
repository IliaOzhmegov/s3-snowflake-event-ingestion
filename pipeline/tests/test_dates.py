from __future__ import annotations

import datetime as dt

import pytest

from ingestion.dates import resolve_landing_date


def test_explicit_param_wins() -> None:
    start = dt.datetime(2026, 12, 6, 1, tzinfo=dt.UTC)
    assert resolve_landing_date("2026-11-30", start) == "2026-11-30"


def test_scheduled_run_processes_its_interval_start_day() -> None:
    # Interval [2026-12-06 01:00, 2026-12-07 01:00) runs after day 6 is complete.
    assert resolve_landing_date(None, dt.datetime(2026, 12, 6, 1, tzinfo=dt.UTC)) == "2026-12-06"


def test_interval_in_other_timezone_is_converted_to_utc() -> None:
    tz = dt.timezone(dt.timedelta(hours=2))
    assert resolve_landing_date(None, dt.datetime(2026, 12, 7, 1, tzinfo=tz)) == "2026-12-06"


def test_manual_run_without_interval_defaults_to_yesterday() -> None:
    now = dt.datetime(2026, 12, 7, 15, tzinfo=dt.UTC)
    assert resolve_landing_date(None, None, now=now) == "2026-12-06"


def test_invalid_param_is_rejected() -> None:
    with pytest.raises(ValueError, match="Invalid isoformat"):
        resolve_landing_date("06.12.2026", None)


def test_default_start_is_three_days_ago_at_utc_midnight() -> None:
    from ingestion.dates import default_start_date

    now = dt.datetime(2026, 12, 9, 15, 30, tzinfo=dt.UTC)
    assert default_start_date(None, now) == dt.datetime(2026, 12, 6, tzinfo=dt.UTC)
    assert default_start_date("  ", now) == dt.datetime(2026, 12, 6, tzinfo=dt.UTC)


def test_configured_start_date_wins() -> None:
    from ingestion.dates import default_start_date

    assert default_start_date("2026-12-01") == dt.datetime(2026, 12, 1, tzinfo=dt.UTC)
