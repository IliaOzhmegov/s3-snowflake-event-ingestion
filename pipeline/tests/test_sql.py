from __future__ import annotations

import re

import pytest

from ingestion.sql import SQL_DIR, ddl_statements, escape_literal, render

STAGE = "s3://prod-grover-operational-events-1/events/"


def _code(sql: str) -> str:
    """SQL without -- comments."""
    return re.sub(r"--[^\n]*", "", sql)


def test_ddl_renders_in_order_one_statement_each() -> None:
    statements = ddl_statements(stage_url=STAGE, storage_integration="GROVER_RAW_S3_INTEGRATION")
    assert len(statements) == len(list((SQL_DIR / "ddl").glob("*.sql"))) == 6
    assert "FILE FORMAT" in statements[0]
    assert f"URL = '{STAGE}'" in statements[1]
    assert "UNRESOLVED_LOAD_FAILURES" in statements[5]  # after LOAD_AUDIT, which it reads
    assert all(_code(s).count(";") == 1 and s.endswith(";") for s in statements)


def test_ddl_is_idempotent() -> None:
    for statement in ddl_statements(stage_url=STAGE, storage_integration="X"):
        assert any(
            idempotent in statement
            for idempotent in ("IF NOT EXISTS", "CREATE OR REPLACE VIEW", "CREATE OR ALTER TABLE")
        )


def test_copy_reads_only_the_landing_day_and_never_overwrites() -> None:
    sql = render("load/copy_into.sql", landing_date="2026-12-06", run_id="manual__x")
    assert "FROM @EVENTS_STAGE/dt=2026-12-06/" in sql
    assert "'2026-12-06'::DATE" in sql
    for forbidden in ("FORCE", "PURGE", "TRUNCATE", "OVERWRITE", "DELETE"):
        assert forbidden not in _code(sql).upper()


def test_copy_is_atomic_per_file() -> None:
    # SKIP_FILE: a file loads completely or not at all (no partial files), others still load.
    sql = _code(render("load/copy_into.sql", landing_date="2026-12-06", run_id="r"))
    assert "ON_ERROR = SKIP_FILE" in sql
    assert "CONTINUE" not in sql


def test_run_id_is_escaped() -> None:
    sql = render("load/copy_into.sql", landing_date="2026-12-06", run_id="x'; DROP TABLE T; --")
    assert "'x''; DROP TABLE T; --'" in sql


@pytest.mark.parametrize("bad", ["2026-12-6", "2026-12-06'; --", "yesterday"])
def test_landing_date_must_be_iso(bad: str) -> None:
    with pytest.raises(ValueError, match="landing_date"):
        render("load/list_landing_files.sql", landing_date=bad)


def test_missing_variable_fails_loudly() -> None:
    with pytest.raises(Exception, match="landing_date"):
        render("checks/day_stats.sql")


def test_escape_literal() -> None:
    assert escape_literal("it's a \\ path") == "it''s a \\\\ path"


def test_latest_audit_covers_the_lookback_days_only() -> None:
    sql = render(
        "checks/latest_audit.sql",
        pipeline="events_copy_into",
        from_date="2026-12-04",
        landing_date="2026-12-06",
    )
    assert "BETWEEN '2026-12-04'::DATE AND '2026-12-06'::DATE - 1" in sql


def test_unresolved_failures_exclude_the_current_day() -> None:
    sql = render(
        "checks/unresolved_failures.sql", pipeline="events_copy_into", landing_date="2026-12-06"
    )
    assert "FROM UNRESOLVED_LOAD_FAILURES" in sql
    assert "LANDING_DATE != '2026-12-06'::DATE" in sql
