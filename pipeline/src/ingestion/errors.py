"""Classify Snowflake errors: retry what is transient, fail fast (with a hint) what needs a human.

| Error                                   | Behaviour                        | Manual effort |
|-----------------------------------------|----------------------------------|---------------|
| connection timeout, network, warehouse  | raised as-is -> Airflow retries  | none          |
| permission / missing object / S3 access | fail fast, no retries, with hint | fix infra     |
| SQL compilation / unsupported feature   | fail fast, no retries, with hint | fix SQL/DDL   |
| anything else                           | raised as-is -> Airflow retries  | read the log  |

Corrupted files and malformed JSON are not exceptions: COPY skips the file (ON_ERROR = SKIP_FILE) or
keeps the line, and check_and_audit reports them (see checks.py).
"""

from __future__ import annotations

from enum import StrEnum

# Snowflake error numbers: 3001 insufficient privileges, 2003 object does not exist or not
# authorized, 2043 object does not exist or operation cannot be performed.
_PERMISSION_ERRNOS = {3001, 2003, 2043}
_PERMISSION_TEXT = (
    "insufficient privileges",
    "not authorized",
    "access denied",
    "accessdenied",
    "failed to access remote file",
)

PERMISSION_HINT = (
    "fix infrastructure, retrying will not help: check that Airflow's role has the grants from "
    "infra/terraform/snowflake (warehouse, database, schema, integration usage) and that the "
    "storage integration's IAM role can read the bucket (task link:plan)"
)


DETERMINISTIC_HINT = (
    "fix the SQL or DDL, retrying will not help: the statement is invalid or uses an unsupported "
    "feature (see pipeline/sql and the Snowflake error above)"
)

# SQLSTATE classes that never succeed on retry: 42 syntax / compilation, 0A unsupported feature.
_DETERMINISTIC_SQLSTATE_CLASSES = ("42", "0A")


class ErrorKind(StrEnum):
    PERMISSION = "PERMISSION"
    DETERMINISTIC = "DETERMINISTIC"
    RETRYABLE = "RETRYABLE"


def classify(exc: BaseException) -> ErrorKind:
    """Fail fast only for errors a retry cannot fix; everything else stays retryable."""
    from snowflake.connector import errors

    if not isinstance(exc, errors.Error):
        return ErrorKind.RETRYABLE
    if isinstance(exc, errors.OperationalError | errors.InterfaceError):
        return ErrorKind.RETRYABLE  # network, timeouts, login hiccups
    message = str(exc).lower()
    if exc.errno in _PERMISSION_ERRNOS or any(text in message for text in _PERMISSION_TEXT):
        return ErrorKind.PERMISSION
    if (exc.sqlstate or "").startswith(_DETERMINISTIC_SQLSTATE_CLASSES):
        return ErrorKind.DETERMINISTIC
    return ErrorKind.RETRYABLE
