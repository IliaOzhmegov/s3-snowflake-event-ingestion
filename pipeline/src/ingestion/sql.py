"""Load and render the SQL files in pipeline/sql.

All values are rendered into SQL as text, so they are checked or escaped here: dates must be ISO
dates, integers must be ints, and strings are escaped for single-quoted Snowflake literals (the
templates provide the quotes). Identifiers (e.g. the storage integration) are validated in Settings.
"""

from __future__ import annotations

import datetime as dt
import os
import re
from pathlib import Path
from typing import Any

from jinja2 import Environment, StrictUndefined

SQL_DIR = Path(os.environ.get("INGESTION_SQL_DIR", Path(__file__).resolve().parents[2] / "sql"))

_ENV = Environment(undefined=StrictUndefined, keep_trailing_newline=True, autoescape=False)
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def escape_literal(value: str) -> str:
    """Escape for use inside a single-quoted Snowflake string literal."""
    return value.replace("\\", "\\\\").replace("'", "''")


def _prepare(key: str, value: Any) -> Any:
    if isinstance(value, bool):
        raise TypeError(f"{key}: booleans are not supported")
    if isinstance(value, int):
        return value
    if isinstance(value, dt.date):
        return value.isoformat()
    if not isinstance(value, str):
        raise TypeError(f"{key}: unsupported type {type(value).__name__}")
    if key == "landing_date" and not _DATE.match(value):
        raise ValueError(f"landing_date must be YYYY-MM-DD, got {value!r}")
    return escape_literal(value)


def render(relative_path: str, **context: Any) -> str:
    template = _ENV.from_string((SQL_DIR / relative_path).read_text())
    return template.render(**{k: _prepare(k, v) for k, v in context.items()}).strip()


def ddl_statements(**context: Any) -> list[str]:
    """All DDL files in order (01_, 02_, ...), one statement each."""
    return [render(f"ddl/{p.name}", **context) for p in sorted((SQL_DIR / "ddl").glob("*.sql"))]
