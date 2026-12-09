"""Runtime settings from environment variables (set by docker-compose / MWAA environment config)."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass

_IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_$]*$")


def _env(name: str, default: str) -> str:
    value = os.environ.get(name, "").strip()
    return value or default


@dataclass(frozen=True, slots=True)
class Settings:
    snowflake_conn_id: str = "snowflake_default"
    # s3://<bucket>/<prefix>/ - the stage root; files live under dt=YYYY-MM-DD/.
    stage_url: str = ""
    storage_integration: str = "GROVER_RAW_S3_INTEGRATION"
    # Share of listed files that may fail to load before the day fails (they are still recorded and
    # notified). Illustrative default: set it from the data completeness SLA.
    max_failed_file_rate: float = 0.01
    # Share of malformed (non-JSON) lines above which a day fails instead of warning.
    max_malformed_rate: float = 0.05
    # Each run also checks this many earlier days for files that arrived after their run; 0 = off.
    lookback_days: int = 2
    # Slack incoming webhook for notifications; empty = log only.
    slack_webhook_url: str = ""
    min_file_bytes: int = 2 * 1024
    max_file_bytes: int = 16 * 1024

    def __post_init__(self) -> None:
        if not _IDENT.match(self.storage_integration):
            raise ValueError(f"invalid storage integration name: {self.storage_integration!r}")
        if self.stage_url and not re.match(r"^s3://[a-z0-9.\-]+/([^'\s]*/)?$", self.stage_url):
            raise ValueError(f"stage url must look like s3://bucket/prefix/: {self.stage_url!r}")
        for name in ("max_failed_file_rate", "max_malformed_rate"):
            if not 0 <= getattr(self, name) <= 1:
                raise ValueError(f"{name} must be in [0, 1]")
        if not 0 <= self.lookback_days <= 30:
            raise ValueError("lookback_days must be in [0, 30]")
        if self.slack_webhook_url and not self.slack_webhook_url.startswith("https://"):
            raise ValueError("slack webhook url must start with https://")

    @classmethod
    def from_env(cls) -> Settings:
        return cls(
            snowflake_conn_id=_env("INGESTION_SNOWFLAKE_CONN_ID", "snowflake_default"),
            stage_url=_env("INGESTION_STAGE_URL", ""),
            storage_integration=_env("INGESTION_STORAGE_INTEGRATION", "GROVER_RAW_S3_INTEGRATION"),
            max_failed_file_rate=float(_env("INGESTION_MAX_FAILED_FILE_RATE", "0.01")),
            max_malformed_rate=float(_env("INGESTION_MAX_MALFORMED_RATE", "0.05")),
            lookback_days=int(_env("INGESTION_LOOKBACK_DAYS", "2")),
            slack_webhook_url=_env("ALERT_SLACK_WEBHOOK_URL", ""),
        )
