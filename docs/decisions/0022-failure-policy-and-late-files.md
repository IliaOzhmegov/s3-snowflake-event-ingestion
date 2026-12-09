# 0022 — Failure policy, completeness and late files

- **Status:** Accepted
- **Date:** 2026-12-09

## Context
ADR 0021 built the day-by-day COPY INTO pipeline. A review against explicit requirements (file atomicity,
completeness, audit, recovery, alerting, downstream gating) found gaps: partially loaded files could pass the
completeness check, empty days left no trace, files arriving after their day's run were never loaded or reported,
retried audits could add rows, and downstream could not tell a complete day from a degraded one. The workload is
small (hundreds of 2–16 KiB files a day), so the answer must stay Snowflake/Airflow-native, without new
infrastructure.

## Decisions

### 1. File-level atomicity: `ON_ERROR = SKIP_FILE`
A file loads completely or not at all; other files of the day still load. `CONTINUE` could load part of a file
(its name is then in the table, so a file-level check passes although rows are missing); `ABORT_STATEMENT` lets
one bad file block the whole day. Files skipped by `SKIP_FILE` are marked *load failed*, which the next COPY
retries. Malformed JSON is unaffected (not a COPY error; `TRY_PARSE_JSON` keeps the line). A partially loaded file
(only possible if the option is changed) is treated as **critical**.

### 2. Batch reconciliation with a tolerated failed-file rate
Every file listed under the day's prefix must be in the raw table; each one that is not is recorded with
Snowflake's error (`LOAD_AUDIT.MISSING_FILES`). The failed-file rate is measured against the whole day's listing,
not the files attempted in this run.

| Failed files | Status | Airflow | Notification |
|---|---|---|---|
| none | PASSED | success | none |
| ≤ `INGESTION_MAX_FAILED_FILE_RATE` (1 %) | WARNING | success | warning |
| > threshold | FAILED | failed, no retries | alert |
| all | FAILED | failed | critical |
| no files | NO_DATA | success (skipped) | none |

The malformed-line rate (`INGESTION_MAX_MALFORMED_RATE`, 5 %) is a separate check. Both defaults are starting
points to be set from the completeness SLA. Byte-weighted rates (`FAILED_BYTES`, `FAILED_BYTE_RATE`) are recorded
too.

### 3. Completeness is signalled to downstream, not the run state
A tolerated failure keeps the run green, so a green run does not mean "complete". Only the last task,
`publish_complete_day`, emits the Airflow asset, and only for a day that passed the completeness checks; its event
`extra` carries the status (PASSED/WARNING) and counts. SQL consumers can use `LOAD_AUDIT.IS_COMPLETE`. The raw
table still holds the rows of incomplete days: actually keeping consumers away from them (scheduling on the asset,
filtering on `IS_COMPLETE`) is the downstream implementation's responsibility, outside this pipeline.

### 4. Late files: lookback that reuses the normal path
Each run looks at the previous `INGESTION_LOOKBACK_DAYS` (2) days **that already have an audit row** (so catch-up
runs never race for each other's days). Files that are neither loaded nor known failures arrived late; for such a
day the DAG triggers itself (`TriggerDagRunOperator`, mapped, run id `late__<day>__<time>`) with
`landing_date = <day>`. That run is the same, already-tested path as a manual reprocess: COPY loads only the new
files (load metadata), then checks, audit and asset. Known failures are excluded, so a still-broken file is not
retried and re-alerted every day. Alternatives rejected: re-running COPY for N days inside every run (duplicates
the check/audit logic per day) and Snowpipe for late files (its own ADR 0004 path, not needed at this volume).

### 5. Audit: one row per run, also for empty days and infrastructure failures
The audit write is a `MERGE` keyed by (pipeline, landing day, Airflow run id): a retried task updates its row.
Empty days write `NO_DATA`, without a notification: whether an empty day is an incident depends on the source
(operational events: almost certainly; a bank feed on a weekend: expected). Production needs a per-source delivery
calendar to decide that; until then catch-up over empty days would only produce noise. A task that fails after its last retry triggers an alert and, best effort, a `FAILED`
row ("infrastructure error"), so `LOAD_AUDIT` explains every day it has seen. The COPY's query id is stored for
`COPY_HISTORY`; `QUERY_TAG` covers the other statements.

### 6. Retries only where they can help
Network/timeouts/warehouse hiccups: 2 retries. Access errors and deterministic SQL errors (SQLSTATE classes `42`,
`0A`) fail fast with a hint. File-content errors never raise (SKIP_FILE) and failed checks bypass retries.

## Consequences
- Every day is answerable from `LOAD_AUDIT` (latest row per day) and `UNRESOLVED_LOAD_FAILURES`.
- Recovery is one command (`task dag:reprocess -- <day>`), or automatic for late files within the lookback.
- `FORCE = TRUE` is never used; rejected source files stay in S3 (read-only access).
- Documented, not built: deduplication of repeated warnings, 24 h escalation of unresolved failures, recovery
  notifications, an alert for an expected day that stays `NO_DATA`.
