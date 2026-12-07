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
    # Share of malformed (non-JSON) lines above which a day fails instead of warning.
    max_malformed_rate: float = 0.05
    min_file_bytes: int = 2 * 1024
    max_file_bytes: int = 16 * 1024

    def __post_init__(self) -> None:
        if not _IDENT.match(self.storage_integration):
            raise ValueError(f"invalid storage integration name: {self.storage_integration!r}")
        if self.stage_url and not re.match(r"^s3://[a-z0-9.\-]+/([^'\s]*/)?$", self.stage_url):
            raise ValueError(f"stage url must look like s3://bucket/prefix/: {self.stage_url!r}")
        if not 0 <= self.max_malformed_rate <= 1:
            raise ValueError("max_malformed_rate must be in [0, 1]")

    @classmethod
    def from_env(cls) -> Settings:
        return cls(
            snowflake_conn_id=_env("INGESTION_SNOWFLAKE_CONN_ID", "snowflake_default"),
            stage_url=_env("INGESTION_STAGE_URL", ""),
            storage_integration=_env("INGESTION_STORAGE_INTEGRATION", "GROVER_RAW_S3_INTEGRATION"),
            max_malformed_rate=float(_env("INGESTION_MAX_MALFORMED_RATE", "0.05")),
        )
