# 0021 — COPY INTO pipeline: lossless raw lines, landing-day runs, audited checks

- **Status:** Accepted
- **Date:** 2026-12-07

## Context
The DAG `events_copy_into` implements path 1 of 0004 under the rules of 0007 (incremental, idempotent, edge
cases handled). Three design questions came up while building it.

## Decisions

### 1. Load each line as a raw string, parse with `TRY_PARSE_JSON` (instead of a JSON file format + `VALIDATE`)
The file format reads every line as one `VARCHAR` (`TYPE = CSV, FIELD_DELIMITER = NONE`); the COPY transformation
stores `RAW_LINE` and `PAYLOAD = TRY_PARSE_JSON(RAW_LINE)`.
- **Nothing is ever dropped:** a malformed line is stored with `PAYLOAD = NULL` and surfaced in the view
  `LIFECYCLE_EVENTS_LOAD_ERRORS` with file and line number. With a JSON file format, `ON_ERROR = CONTINUE` skips
  bad lines, and `VALIDATE()` — the way to retrieve them — does not support COPY with transformations, which we
  need for the lineage columns.
- The raw table is the exact delivered content, so any parsing bug can be fixed downstream and replayed.

### 2. A run processes one landing day; the day comes from the data interval
Schedule `CronDataIntervalTimetable("0 1 * * *", UTC)`: the run starting at D+1 01:00 has data interval
`[D 01:00, D+1 01:00)` and processes `dt=D`, a complete landing day. `catchup=True` backfills missed days.
A `landing_date` param overrides it for manual reruns; Airflow 3 manual runs without a data interval default to
yesterday (UTC).

### 3. Checks compare S3 with the table and write an audit row
After COPY, `check_and_audit`:

| Check | Verdict |
|---|---|
| every file LISTed under `dt=` is in the raw table | missing → **FAILED** |
| COPY reported failed / partially loaded files | **FAILED** |
| files listed but 0 rows | **FAILED** |
| malformed lines > `INGESTION_MAX_MALFORMED_RATE` (5 %) | **FAILED**; below → WARNING |
| files outside 2–16 KB | WARNING |
| duplicate `event_id`s, late events (event date < landing date) | INFO (kept in raw; dbt dedups) |

Every run inserts a row into `LOAD_AUDIT` (files listed / loaded / in table, rows, malformed, duplicates, late
events, status, messages) — observability that survives Airflow log retention, queryable by data champions.

## Other choices
- **Airflow has no AWS credentials**: LIST and COPY go through the stage's storage integration.
- **Empty day → skipped, not failed** (`AirflowSkipException` in `list_landing_files`): a quiet day or a backfill
  over days without data is not an incident. Production would add an alert when an expected day stays empty.
- **Retries are safe** (2 retries): DDL is idempotent, COPY skips loaded files, checks are read-only + one insert.
- **`QUERY_TAG = airflow:events_copy_into:<dt>`** on every session, so each run's queries are findable in
  Snowflake's query history.
- All SQL lives in `pipeline/sql/` (linted by sqlfluff); values are validated/escaped by `ingestion.sql`.

## Consequences
- Verified on real data: a first run loaded 60 files / 1,506 lines for `dt=2026-12-04` (16 malformed → WARNING,
  33 duplicates → INFO); an immediate rerun loaded 0 files and produced the same table state.
- Files added to an already-processed `dt=` prefix are picked up by rerunning that day (idempotent).
