"""Thin helpers over the Airflow Snowflake hook."""

from __future__ import annotations

from typing import Any


def query_dicts(hook: Any, sql: str) -> list[dict[str, Any]]:
    """Run one statement and return rows as dicts with lower-case keys (LIST/COPY/SELECT)."""
    from snowflake.connector import DictCursor

    with hook.get_conn() as conn, conn.cursor(DictCursor) as cursor:
        cursor.execute(sql)
        return [{k.lower(): v for k, v in row.items()} for row in cursor.fetchall()]
