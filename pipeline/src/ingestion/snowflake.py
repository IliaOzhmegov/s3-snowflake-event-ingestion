"""Thin helpers over the Airflow Snowflake hook."""

from __future__ import annotations

from typing import Any


def query_dicts(hook: Any, sql: str) -> list[dict[str, Any]]:
    """Run one statement and return rows as dicts with lower-case keys (LIST/COPY/SELECT)."""
    return query_dicts_with_id(hook, sql)[0]


def query_dicts_with_id(hook: Any, sql: str) -> tuple[list[dict[str, Any]], str]:
    """Like query_dicts, plus the Snowflake query id (for COPY_HISTORY / QUERY_HISTORY lookups)."""
    from snowflake.connector import DictCursor

    with hook.get_conn() as conn, conn.cursor(DictCursor) as cursor:
        cursor.execute(sql)
        rows = [{k.lower(): v for k, v in row.items()} for row in cursor.fetchall()]
        return rows, str(cursor.sfqid or "")
