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
    ],
)
def test_invalid_settings(kwargs: dict) -> None:
    with pytest.raises(ValueError, match=r"\w"):
        Settings(**kwargs)
