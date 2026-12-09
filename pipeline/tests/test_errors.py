from __future__ import annotations

import pytest
from snowflake.connector import errors

from ingestion.errors import ErrorKind, classify


@pytest.mark.parametrize(
    "exc",
    [
        errors.ProgrammingError(msg="Insufficient privileges to operate on schema", errno=3001),
        errors.ProgrammingError(msg="Object 'EVENTS_STAGE' does not exist or not authorized."),
        errors.ProgrammingError(msg="Failed to access remote file: access denied.", errno=91016),
    ],
)
def test_access_errors_fail_fast(exc: Exception) -> None:
    assert classify(exc) is ErrorKind.PERMISSION


@pytest.mark.parametrize(
    "exc",
    [
        errors.OperationalError(msg="Connection timed out", errno=250001),
        errors.InterfaceError(msg="Connection reset"),
        errors.ProgrammingError(msg="Warehouse 'GROVER_INGEST_WH' cannot be resumed", errno=90064),
        TimeoutError("socket timeout"),
    ],
)
def test_transient_and_unknown_errors_are_retried(exc: Exception) -> None:
    assert classify(exc) is ErrorKind.RETRYABLE


@pytest.mark.parametrize(
    "exc",
    [
        errors.ProgrammingError(
            msg="Unsupported feature 'CREATE OR ALTER TABLE column add'", sqlstate="0A000"
        ),
        errors.ProgrammingError(msg="SQL compilation error: syntax error", sqlstate="42000"),
    ],
)
def test_sql_and_ddl_errors_fail_fast(exc: Exception) -> None:
    assert classify(exc) is ErrorKind.DETERMINISTIC
