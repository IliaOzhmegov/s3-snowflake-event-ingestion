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
`[D 01:00, D+1 01:00)` and processes `dt=D`, a complete landing day. `catchup=True` backfills missed days; the catch-up
start defaults to 3 days ago (the generator's days) unless `INGESTION_START_DATE` is set, so a fresh setup does not
replay weeks of empty days.
A `landing_date` param overrides it for manual reruns; Airflow 3 manual runs without a data interval default to
yesterday (UTC).

### 3. Checks compare S3 with the table and write an audit row
After COPY, `check_and_audit`:

| Check | Verdict |
|---|---|
| every file LISTed under `dt=` is in the raw table | missing ≤ `INGESTION_MAX_FAILED_FILE_RATE` (1 %) → WARNING, above → **FAILED**, all → FAILED + critical |
| COPY reported partially loaded files (impossible with `SKIP_FILE`) | **FAILED** |
| files listed but 0 rows | **FAILED** |
| malformed lines > `INGESTION_MAX_MALFORMED_RATE` (5 %) | **FAILED**; below → WARNING |
| files outside 2–16 KB | WARNING |
| duplicate `event_id`s, late events (event date < landing date) | INFO (kept in raw; dbt dedups) |

Every run writes one row to `LOAD_AUDIT` (a `MERGE` per run: files listed / loaded / in table, rows, malformed,
duplicates, late events, failed files and bytes, status, messages) — also for empty days (`NO_DATA`) and, best
effort, for infrastructure failures; observability that survives Airflow log retention, queryable by data
champions. The failure policy, completeness gating and late files are decided in
[ADR 0022](0022-failure-policy-and-late-files.md).

### 4. File-level atomicity: `ON_ERROR = SKIP_FILE` (was `CONTINUE`)
With `CONTINUE`, a file Snowflake cannot fully read (e.g. invalid UTF-8) is *partially* loaded; its name is then
in the raw table, so the file-level completeness check passes although rows are missing, and the docs give no
guarantee that a later COPY retries a partially loaded file. `ABORT_STATEMENT` avoids partial files but lets one
bad file block the whole day. `SKIP_FILE` skips only the bad file: it is marked *load failed*, which the next COPY
retries ([Snowflake: load metadata](https://docs.snowflake.com/en/user-guide/data-load-considerations-load)).
Malformed JSON is unaffected — it is not a COPY error, `TRY_PARSE_JSON` keeps the line.

Every skipped file and Snowflake's error go to `LOAD_AUDIT.MISSING_FILES`. A configurable share of failed files
(`INGESTION_MAX_FAILED_FILE_RATE`, default 1 %, to be set from the completeness SLA) is tolerated: the run
succeeds with `WARNING` and a Slack notification; above it the run fails (no retries: it needs remediation) with
an alert, and a day where every file failed is a critical alert. Completeness gates downstream separately: only
`publish_complete_day` emits the asset, and it is skipped while any file is missing, so a tolerated failure
is never signalled as a complete day (what downstream does with that signal is its own responsibility). After re-delivery, `task dag:reprocess` loads only the missing files.
One notification per run (the checks' level; task failures after the last retry via `on_failure_callback`),
which also reports the unresolved backlog from earlier days (view `UNRESOLVED_LOAD_FAILURES`). Access errors (insufficient privileges, object not authorized, S3 access denied)
fail fast with a hint instead of burning retries; everything else is retried (`ingestion.errors`).
Snowflake's error tables (`ERROR_LOGGING = TRUE`, supported with `SKIP_FILE`) would add per-file error history;
not enabled yet.

## Other choices
- **Airflow has no AWS credentials**: LIST and COPY go through the stage's storage integration.
- **Empty day → `NO_DATA`, skipped, not failed** (`list_landing_files` writes the audit row, then
  `AirflowSkipException`): a quiet day or a backfill over days without data is not an incident. Production
  would add an alert when an expected day stays empty.
- **Retries are safe** (2 retries): DDL is idempotent, COPY skips loaded files, checks are read-only and the
  audit is one `MERGE` per run.
- **`QUERY_TAG = airflow:events_copy_into:<dt>`** on every session, so each run's queries are findable in
  Snowflake's query history.
- All SQL lives in `pipeline/sql/` (linted by sqlfluff); values are validated/escaped by `ingestion.sql`.

## Consequences
- Verified on real data: a first run loaded 60 files / 1,506 lines for `dt=2026-12-04` (16 malformed → WARNING,
  33 duplicates → INFO); an immediate rerun loaded 0 files and produced the same table state.
- Files added to an already-processed `dt=` prefix are picked up by the lookback (ADR 0022) or by rerunning
  that day (idempotent).
