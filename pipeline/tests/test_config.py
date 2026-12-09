from __future__ import annotations

import pytest

from ingestion.config import Settings


def test_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INGESTION_STAGE_URL", "s3://prod-bkt-1/events/")
    monkeypatch.setenv("INGESTION_MAX_MALFORMED_RATE", "0.1")
    s = Settings.from_env()
    assert (s.stage_url, s.max_malformed_rate, s.snowflake_conn_id) == (
        "s3://prod-bkt-1/events/",
        0.1,
        "snowflake_default",
    )


@pytest.mark.parametrize(
    "kwargs",
    [
        {"storage_integration": "X; DROP"},
        {"stage_url": "s3://bkt/events"},  # missing trailing slash
        {"stage_url": "https://bkt/events/"},
        {"max_malformed_rate": 2.0},
        {"max_failed_file_rate": -0.1},
        {"lookback_days": -1},
        {"slack_webhook_url": "http://insecure"},
    ],
)
def test_invalid_settings(kwargs: dict) -> None:
    with pytest.raises(ValueError, match=r"\w"):
        Settings(**kwargs)


def test_failed_file_rate_and_webhook_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INGESTION_MAX_FAILED_FILE_RATE", "0.02")
    monkeypatch.setenv("ALERT_SLACK_WEBHOOK_URL", "https://hooks.slack.com/services/x")
    s = Settings.from_env()
    assert (s.max_failed_file_rate, s.slack_webhook_url) == (
        0.02,
        "https://hooks.slack.com/services/x",
    )


def test_defaults() -> None:
    assert (Settings().max_failed_file_rate, Settings().slack_webhook_url) == (0.01, "")


def test_lookback_days(monkeypatch: pytest.MonkeyPatch) -> None:
    assert Settings().lookback_days == 2
    monkeypatch.setenv("INGESTION_LOOKBACK_DAYS", "0")
    assert Settings.from_env().lookback_days == 0
