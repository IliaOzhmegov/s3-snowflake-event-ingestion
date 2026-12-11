# S3 → Snowflake event ingestion

Re-architecture of a legacy *full-scan + overwrite* ingestion into an **incremental, idempotent, audited** load of
small operational event files from AWS S3 into Snowflake, orchestrated by Apache Airflow.

## TL;DR for reviewers

- **Generator:** public image [`iliaozhmegovtech/grover-event-generator`](https://hub.docker.com/r/iliaozhmegovtech/grover-event-generator)
  writes 20–60 NDJSON files (2–16 KB, random names) per day for the last 3 days to `s3://<bucket>/events/dt=YYYY-MM-DD/`,
  with malformed lines, duplicates and late events on purpose.
- **Incremental, not full-scan:** each Airflow run reads one `dt=` folder; `COPY INTO` appends and Snowflake's load
  metadata skips files already loaded, so reruns and backfills are no-ops. Nothing is ever overwritten.
- **Nothing lost, nothing partial:** every line is stored raw (`TRY_PARSE_JSON`, malformed JSON kept); a file loads
  completely or not at all (`ON_ERROR = SKIP_FILE`); late files are picked up by a lookback.
- **Every day explained:** each run reconciles S3 against the table and writes one `LOAD_AUDIT` row
  (`PASSED` / `WARNING` / `FAILED` / `NO_DATA`); a configurable failed-file threshold decides pass/fail; an asset
  event is emitted only for a day that passed the completeness checks.
- **Start reading at:** [`copy_into.sql`](pipeline/sql/load/copy_into.sql),
  [`events_copy_into.py`](pipeline/dags/events_copy_into.py), [`checks.py`](pipeline/src/ingestion/checks.py),
  then [Failures and recovery](#failures-and-recovery) and [ADR 0022](docs/decisions/0022-failure-policy-and-late-files.md).
- **Run it:** 10 steps below (Task, Docker, AWS SSO, Snowflake, Terraform); tear down with
  [Clean up](#clean-up).

## Before you start

> **Tested on macOS** (Apple Silicon, OrbStack as the Docker runtime). Linux should work, as every step uses standard tools
> (Docker, AWS CLI, `sh`), but it has not been tested.

To run the pipeline end to end you need the following. Install Task first; `task doctor` then checks
everything else that can be checked from your machine.

| You need | For |
|---|---|
| [Task](https://taskfile.dev) (see *Install Task*) | running every step below |
| Docker with Compose v2, ~4 GB RAM for Docker, port 8080 free | generator image + Airflow stack |
| AWS CLI v2, credentials allowed to create an S3 bucket and an IAM role | landing bucket + the role Snowflake assumes |
| A Snowflake account where you can create a warehouse, database, role, user and a storage integration (the integration needs `ACCOUNTADMIN` or the `CREATE INTEGRATION` privilege; a trial works). Not checked by `task doctor`: a missing privilege shows up as an error when you run the Snowflake setup | database, roles, Airflow's user, storage integration |
| `openssl` (preinstalled on macOS/Linux) | Airflow's key pair for Snowflake |
| Terraform ≥ 1.6 | Snowflake, AWS and the link between them |

## Run it end to end

After installing Task, almost every step is one [Task](https://taskfile.dev) command (`task --list` shows all; each
task is a few readable lines in [`Taskfile.yml`](Taskfile.yml) if you prefer to run the commands by hand).

### 1. Install Task
macOS:
```bash
brew install go-task
task --version
```
Linux (make sure `~/.local/bin` is on your `PATH`):
```bash
sh -c "$(curl -fsSL https://taskfile.dev/install.sh)" -- -d -b ~/.local/bin
task --version
```
Other options (apt, snap, npm, Windows): [taskfile.dev/installation](https://taskfile.dev/installation/).

### 2. Clone
```bash
git clone https://github.com/IliaOzhmegov/s3-snowflake-event-ingestion.git
cd s3-snowflake-event-ingestion
```

### 3. Configure `.env`
```bash
cp .env.example .env
```
Open it in any editor (e.g. `vim .env`) and fill in:
- `AWS_PROFILE` (your AWS SSO profile),
- `AWS_DEFAULT_REGION` (the region of your Snowflake account),
- `SNOWFLAKE_ORGANIZATION_NAME`,
- `SNOWFLAKE_ACCOUNT_NAME` (your account identifier is `<org>-<account>`),
- `SNOWFLAKE_ADMIN_USER` (your Snowflake login; gets the developer role).

Leave `S3_BUCKET` empty for now; you set it in *Create AWS infrastructure*.

Then log in to AWS. Sessions expire, so repeat this whenever a task reports missing or expired credentials:
```bash
task aws:login
```

**If you're on Linux**, also run:
```bash
sed -i "s/^AIRFLOW_UID=.*/AIRFLOW_UID=$(id -u)/" .env
```
because the Airflow containers must run as your user to read Airflow's private key in `.secrets/`
([Airflow docs](https://airflow.apache.org/docs/apache-airflow/stable/howto/docker-compose/index.html#setting-the-right-airflow-user)).

### 4. Check prerequisites
```bash
task doctor
```
Read-only. Checks Docker (running, Compose v2, memory), port 8080, AWS CLI v2 and working credentials, Task,
`openssl` and Terraform (plus `uv`, optional); prints ✔ / ✘ with a hint for anything missing.

The next three steps use Terraform (details: `infra/terraform/*/README.md`).

### 5. Create Snowflake infrastructure
Warehouse, database, schema, loader role and Airflow's service user.

Print the one-time bootstrap SQL, then run it as `ACCOUNTADMIN` in a Snowsight worksheet (it creates the
`TERRAFORM_SVC` user Terraform logs in as):
```bash
task sf:bootstrap-sql
```
Review the plan, then apply it:
```bash
task sf:plan
task sf:apply
```

### 6. Create AWS infrastructure
Set the bucket name in `.env` (`prod-grover-operational-events-<your AWS account id>`; an existing value is kept):
```bash
task aws:bucket-name
```
Then:
```bash
task aws:plan && task aws:apply
```

### 7. Bridge Snowflake and AWS
A storage integration in Snowflake and a read-only IAM role it assumes in AWS.
```bash
task link:plan && task link:apply
```

### 8. Generate source data
```bash
task gen:run
```
Pulls the public image `iliaozhmegovtech/grover-event-generator:latest` and runs it with your `.env`. It writes
20–60 files per day for the last 3 complete days (UTC) to `s3://$S3_BUCKET/events/dt=YYYY-MM-DD/`,
including a few malformed lines, duplicate deliveries and late events on purpose. Options go after `--`
(e.g. `task gen:run -- --seed 42`); all options: [`generator/README.md`](generator/README.md).

Without Task, pull and run the image directly (the `~/.aws` mount passes your SSO login to the container):
```bash
docker pull iliaozhmegovtech/grover-event-generator:latest
docker run --rm --env-file .env -v ~/.aws:/home/app/.aws:ro iliaozhmegovtech/grover-event-generator:latest
```

### 9. Start Airflow and load
```bash
task up
```
Open http://localhost:8080 (login `airflow` / `airflow`) and **unpause `events_copy_into`**. Catch-up creates one
run per landing day, by default for the last 3 days (UTC), exactly the days the generator wrote; runs go one at a
time. Days with files are **loaded and checked**; a day without files is recorded as `NO_DATA` and skipped. To
backfill further, set `INGESTION_START_DATE=YYYY-MM-DD` in `.env`. To (re)load one landing day directly:
`task dag:reprocess -- YYYY-MM-DD` (the landing day itself, e.g. `task dag:reprocess -- 2026-12-10`).

### 10. Verify
In a Snowsight worksheet:
```sql
USE ROLE GROVER_RAW_DEVELOPER;

-- One row per DAG run: listed vs loaded files, rows, malformed / duplicate / late events, verdict
SELECT LANDING_DATE, FILES_LISTED, FILES_LOADED_THIS_RUN, FILES_IN_TABLE, ROWS_TOTAL,
       ROWS_MALFORMED, DUPLICATE_EVENTS, LATE_EVENTS, STATUS, MESSAGES
FROM GROVER_RAW.OPERATIONAL_EVENTS.LOAD_AUDIT ORDER BY CHECKED_AT DESC;

-- Events per landing day and type (NULL type = malformed line, kept on purpose)
SELECT _LANDING_DATE, PAYLOAD:event_type::STRING AS EVENT_TYPE, COUNT(*)
FROM GROVER_RAW.OPERATIONAL_EVENTS.LIFECYCLE_EVENTS_COPY GROUP BY 1, 2 ORDER BY 1, 2;

-- Malformed lines with their source file and line number
SELECT * FROM GROVER_RAW.OPERATIONAL_EVENTS.LIFECYCLE_EVENTS_LOAD_ERRORS LIMIT 20;
```
**Idempotency check:** rerun any loaded day, e.g. `task dag:reprocess -- 2026-12-10`. That is a new run, so it
adds a new audit row: it shows `FILES_LOADED_THIS_RUN = 0` and the table's row count does not change. (Clearing tasks of an
existing run in the UI reruns the *same* run: its audit row is updated, not duplicated.)

### 11. Extended verification (optional)
Checks from cheapest to most end-to-end. `D` is today (UTC); the generator wrote `D-3`, `D-2` and `D-1`.
Example: on `D = 2026-12-10` the generator wrote 2026-12-07, 2026-12-08 and 2026-12-09.

| Check | Runs where | Needs |
|---|---|---|
| 1. Code: lint, types, unit tests | your machine | nothing in the cloud |
| 2. Integration tests | your machine against real S3 + Snowflake | steps 5–7 |
| 3–5. Pipeline behaviour | Airflow container (terminal) + Snowsight (SQL) | steps 5–9 |
| 6. Nothing left open | Snowsight | steps 5–9 |

1. **Code** (terminal; needs [uv](https://docs.astral.sh/uv/)):
   ```bash
   task setup && task check
   ```
2. **Real cloud** (terminal; writes a few test files under `dt=2000-01-01/` and deletes them afterwards): one
   corrupt file among good ones is skipped whole, a malformed line is kept, a re-delivered file loads alone,
   the audit `MERGE` stays one row per run.
   ```bash
   task test:integration        # expect 2 passed
   ```
3. **First catch-up** (Snowsight): exactly 3 rows (`D-3`…`D-1`), each with `FILES_LISTED = FILES_IN_TABLE`,
   `FAILED_FILES = 0`, `IS_COMPLETE = TRUE`, `PASSED` or `WARNING`; Airflow → Assets shows 3 events.
   ```sql
   USE ROLE GROVER_RAW_DEVELOPER;
   SELECT LANDING_DATE, STATUS, FILES_LISTED, FILES_IN_TABLE, FAILED_FILES, IS_COMPLETE
   FROM GROVER_RAW.OPERATIONAL_EVENTS.LOAD_AUDIT ORDER BY LANDING_DATE;
   ```
4. **Rerun is a no-op** (terminal, then the query above): the new row for that day shows
   `FILES_LOADED_THIS_RUN = 0`.
   ```bash
   task dag:reprocess -- <D-2>          # e.g. task dag:reprocess -- 2026-12-08
   ```
5. **Late file and empty day in one go** (terminal): add one file to `D-1`, then process today, which has no
   files. Today gets a `NO_DATA` row; its lookback finds the new file and triggers a `late__<D-1>__…` run, whose
   row shows `FILES_LISTED` one higher and `FILES_LOADED_THIS_RUN = 1`.
   ```bash
   task gen:run -- --days 1 --end-date <D-1> --files-per-day-min 1 --files-per-day-max 1
   task dag:reprocess -- <D>
   # e.g. on D = 2026-12-10:
   #   task gen:run -- --days 1 --end-date 2026-12-09 --files-per-day-min 1 --files-per-day-max 1
   #   task dag:reprocess -- 2026-12-10
   ```
6. **Nothing left open** (Snowsight): expect 0 rows.
   ```sql
   SELECT * FROM GROVER_RAW.OPERATIONAL_EVENTS.UNRESOLVED_LOAD_FAILURES;
   ```

## Clean up

Tear down in reverse order. Each `*:destroy` task asks you to type `yes`. Run them from the same folder you set up
from: Terraform's state (`infra/terraform/*/terraform.tfstate`) and the keys in `.secrets/` live only there.

1. Stop Airflow and delete its local data (metadata database, logs):
   ```bash
   task down -- -v
   ```
2. Remove the bridge (storage integration + IAM role):
   ```bash
   task link:destroy
   ```
3. Empty the bucket, then delete it:
   ```bash
   task aws:empty
   task aws:destroy
   ```
4. Remove the Snowflake infrastructure (database with all loaded data, warehouse, roles, Airflow's user):
   ```bash
   task sf:destroy
   ```
5. Undo the bootstrap in a Snowsight worksheet as `ACCOUNTADMIN` (`sf:destroy` needs this user, so it goes last):
   ```sql
   DROP USER IF EXISTS TERRAFORM_SVC;
   REVOKE CREATE INTEGRATION ON ACCOUNT FROM ROLE SYSADMIN;
   ```
6. Optionally delete local leftovers: the keys (`rm -rf .secrets`) and the generator image
   (`docker image rm iliaozhmegovtech/grover-event-generator`).

## Overview for reviewers

**What runs where**

| Runs on your machine (Docker) | Real cloud resources (yours) |
|---|---|
| `grover-event-generator` image: writes the source files | an **S3 bucket** (the landing zone) |
| Airflow stack (`docker compose up`): runs the DAG | a **Snowflake account** (the warehouse) |

The only cloud wiring is a one-time link that lets Snowflake read the bucket (storage integration + read-only IAM
role). Airflow needs **no AWS credentials**: it reaches S3 through Snowflake.

**What changed vs. the legacy pipeline**

| Legacy | This solution |
|---|---|
| scans the whole bucket every run | each run reads **one landing-day prefix** `events/dt=YYYY-MM-DD/` |
| overwrites the target table | **appends**; Snowflake's load metadata skips files already loaded → reruns are no-ops |
| bad records break or vanish | **every line is kept**; malformed JSON is flagged, never dropped |
| no visibility | every run **checks S3 vs. table** and writes a row to `LOAD_AUDIT` |

**Read these first (≈ 10 minutes)**
1. [`pipeline/sql/load/copy_into.sql`](pipeline/sql/load/copy_into.sql) — the incremental load itself
2. [`pipeline/dags/events_copy_into.py`](pipeline/dags/events_copy_into.py) — the DAG: six primary ingestion tasks plus two late-file recovery tasks
3. [`pipeline/src/ingestion/checks.py`](pipeline/src/ingestion/checks.py) — what fails a run, what warns
4. [`generator/src/event_generator/generator.py`](generator/src/event_generator/generator.py) — 2–16 KB files by construction
5. [ADR 0021](docs/decisions/0021-copy-into-pipeline-design.md), [ADR 0022](docs/decisions/0022-failure-policy-and-late-files.md)
   and [ADR 0007](docs/decisions/0007-incremental-idempotent-loading.md) — design, failure policy, edge cases

**Status**

| | Status |
|---|---|
| Mock data generator + Docker image | ✅ built, unit-tested, public on Docker Hub (`task gen:push`): [`iliaozhmegovtech/grover-event-generator`](https://hub.docker.com/r/iliaozhmegovtech/grover-event-generator) (amd64 + arm64) |
| COPY INTO pipeline (`events_copy_into`) + docker-compose Airflow | ✅ built, unit + integration tests, verified on real S3 + Snowflake (first load, idempotent rerun, corrupt file, late file, empty day) |
| Infrastructure as code (Terraform: S3, Snowflake, S3 ↔ Snowflake link) | ✅ applied and verified |
| CI on every push / PR | ✅ lint, types, **unit tests**, Dockerfile lint, image build + smoke run, Terraform fmt/validate. ⚠️ No cloud tests: integration and end-to-end runs are manual (`task test:integration`, step 11) |
| Snowpipe auto-ingest path | 📐 designed ([ADR 0004](docs/decisions/0004-two-load-paths.md)), not implemented |
| Staging / production promotion | 📐 designed ([ADR 0013](docs/decisions/0013-environments-and-promotion.md)) |

**Core vs. extras.** The brief's deliverables are the generator, the DAG, docker-compose, tests and this README.
Terraform is what the setup steps use to create the S3 bucket, the Snowflake objects and the link between them.
Everything else — decision records, multi-account AWS, designed-only pieces such as dev clones — is production
context I'd expect in a real data platform; each piece is explained in one short ADR and can be skipped.

## Thought process

1. **Fix the two legacy failures first.** The legacy job is slow because it scans everything and dangerous because it
   overwrites. So each run is scoped to one landing day (`dt=` prefix), and the table is append-only, with
   Snowflake's load metadata making reruns no-ops. Everything else builds on these two changes.
2. **Never lose data silently.** Small event files from many producers *will* contain bad lines, duplicates and late
   events. The raw layer keeps every line as it arrived (with file lineage); bad lines are flagged, not dropped, and
   the run fails only when the error rate says something is really wrong.
3. **Make every run explain itself.** Each run compares what S3 listed with what the table holds and writes one row
   to `LOAD_AUDIT`. Anyone, including a data champion, can answer "did yesterday load completely?" with one query.
4. **Raw stays raw, business logic lives in dbt.** The pipeline stops at a stable, schema-drift-tolerant `VARIANT`
   layer. Deduplication, typing and business rules belong in dbt, where ~30 champions can build on one shared,
   reviewed contract instead of on the ingestion code.
5. **Build the deterministic path, design the event-driven one.** COPY INTO per day is easy to backfill, test and
   reason about, so that is what is built and verified. Snowpipe auto-ingest is the natural production next step and
   is designed, not implemented ([ADR 0004](docs/decisions/0004-two-load-paths.md)).

## How the pipeline works

```mermaid
flowchart LR
    gen["Event generator<br/>public Docker image"] -->|"NDJSON, 2–16 KB"| s3[("S3 landing bucket<br/>events/dt=YYYY-MM-DD/")]

    subgraph airflow["Airflow · events_copy_into"]
        direction TB
        t1["resolve_date<br/>one landing day, daily 01:00 UTC"] --> t2["ensure_objects<br/>idempotent DDL"]
        t2 --> t3["list_landing_files<br/>empty day → NO_DATA"]
        t3 --> t4["copy_into<br/>ON_ERROR = SKIP_FILE"]
        t4 --> t5["check_and_audit<br/>reconcile S3 vs table"]
        t5 --> t6["publish_complete_day<br/>asset event if complete"]
        t2 --> l1["find_late_days<br/>lookback"]
        l1 -.-> l2["reprocess_late_days<br/>late__&lt;day&gt; runs"]
    end

    subgraph sf["Snowflake · GROVER_RAW.OPERATIONAL_EVENTS"]
        direction TB
        integ["Storage integration + EVENTS_STAGE"]
        raw[("LIFECYCLE_EVENTS_COPY<br/>raw line + VARIANT + lineage")]
        err["LIFECYCLE_EVENTS_LOAD_ERRORS<br/>view: malformed lines"]
        audit[("LOAD_AUDIT<br/>one row per run")]
        unres["UNRESOLVED_LOAD_FAILURES<br/>view: files still missing"]
        integ --> raw --> err
        raw ~~~ audit
        audit --> unres
    end

    s3 -->|"read-only IAM role"| sf
    airflow -->|"LIST · COPY INTO · MERGE audit"| sf
    sf -.->|"asset event: day passed completeness checks"| dbt["dbt (out of scope)<br/>dedup, typing, business rules"]
```

**Edge cases**

| Case | Handling |
|---|---|
| Day with no files | audit row `NO_DATA`, run **skipped** (not failed), downstream not triggered |
| Files arriving after their day was processed | the next runs' lookback (`INGESTION_LOOKBACK_DAYS`, 2) finds them and reprocesses that day |
| Rerun / retry / backfill | COPY skips already-loaded files; `catchup=True`; `landing_date` param for manual reloads |
| Malformed JSON lines | stored raw with `PAYLOAD = NULL`, listed in `LIFECYCLE_EVENTS_LOAD_ERRORS`; run **fails** above 5 % |
| Corrupted / unreadable file (e.g. invalid UTF-8) | `ON_ERROR = SKIP_FILE`: skipped **whole** (never partially loaded), other files still load; file and Snowflake's error in `LOAD_AUDIT.MISSING_FILES`; up to 1 % of files `WARNING`, above `FAILED`; retried on rerun |
| Duplicate deliveries (same `event_id`) | kept in raw (that's what the source sent), counted; deduplicated in dbt |
| Late events (event date < landing date) | loaded normally, counted |
| File listed in S3 but missing in the table | recorded; `WARNING` up to 1 % of the day's files, `FAILED` above; downstream not triggered until complete |
| Files outside 2–16 KB | **warning** |
| Schema drift | `VARIANT` — new or changed fields never break the load |

## Failures and recovery

Policy: **file-level atomicity** (a file loads completely or not at all), **batch-level reconciliation** (every
file listed in S3 must be in the raw table; every failure is recorded) and a **completeness signal for
downstream**: `publish_complete_day` emits the Airflow asset `grover_raw.operational_events.lifecycle_events_copy`
only for a day that passed the completeness checks. The raw table itself also holds the rows of incomplete days;
keeping SQL consumers away from them (e.g. dbt filtering on `LOAD_AUDIT.IS_COMPLETE`, or scheduling on the asset)
is up to the downstream implementation, outside this pipeline. Loaded files are always kept. A small share of failed files is tolerated (the run stays green and notifies); above it the run fails.

**A green Airflow run does not mean the day is 100 % complete.** Use one of these instead:
- the asset event (emitted only for days that passed the completeness checks; its `extra` says `PASSED` or
  `WARNING` plus file and row counts),
- `LOAD_AUDIT.IS_COMPLETE` of the day's latest row (for SQL consumers such as dbt),
- `UNRESOLVED_LOAD_FAILURES` for what is still missing.

| Failed files of the day | Audit status | Airflow run | Notification |
|---|---|---|---|
| none | `PASSED` | success | none |
| up to `INGESTION_MAX_FAILED_FILE_RATE` (1 %) | `WARNING` | success, downstream not triggered | Slack warning |
| more than 1 % | `FAILED` | failed | alert |
| all of them | `FAILED` | failed | critical alert ("likely systemic") |
| a partially loaded file (impossible with `SKIP_FILE`; guard) | `FAILED` | failed | critical alert |
| no files at all | `NO_DATA` | success, downstream not triggered | none (see the note below) |

**Is an empty day a problem? It depends on the source.** For these operational events, a day without a single
file almost certainly means the producer or the delivery is broken, so in production `NO_DATA` on the newest day
should notify. For other feeds an empty day is normal: a bank sends no statements on weekends and holidays, a
monthly export is empty most days. The right rule is a per-source delivery calendar (e.g. "daily", "Mon–Fri",
"1st of the month") deciding when `NO_DATA` is expected and when it is an incident. Here `NO_DATA` is recorded but
not notified, because catch-up and backfills over the demo's empty days would otherwise produce a warning per day.

The 1 % is an illustrative starting point, not a standard: set it from the data completeness SLA. With tens of
files a day, one failed file is already above 1 %. Notifications go to the task log and, if
`ALERT_SLACK_WEBHOOK_URL` is set in `.env`, to Slack: **one message per run**, never one per file or per retry.

| Error | What the pipeline does | Where to see it | Manual effort |
|---|---|---|---|
| Connection timeout, network, warehouse briefly unavailable | retries the task (2×, 2 min apart); alert only if all retries fail | Airflow task log | none |
| Malformed JSON lines below 5 % | loads them as raw text, `WARNING`, no notification | `LIFECYCLE_EVENTS_LOAD_ERRORS` | none |
| Corrupted file | skips that file whole, loads the rest, policy above | `LOAD_AUDIT.MISSING_FILES`, `UNRESOLVED_LOAD_FAILURES` | low: ask the source to regenerate, reprocess |
| Permission denied, missing object, S3 access denied | fails at once, no retries, alert with a hint what to check | Airflow task log, alert, `LOAD_AUDIT` (`FAILED`, "infrastructure error") | medium: fix grants / integration |
| SQL compilation error, unsupported feature (e.g. a bad DDL change) | fails at once, no retries, alert with a hint | Airflow task log, alert | medium: fix the SQL |
| Late file (arrived after the day's run) | found by the lookback, day reprocessed automatically | `late__<day>__…` run, new audit row | none |
| Malformed lines above 5 % | loads them, `FAILED`, alert | `LOAD_AUDIT.MESSAGES`, `LIFECYCLE_EVENTS_LOAD_ERRORS` | medium: investigate upstream changes |

`LOAD_AUDIT` has **one row per run** (a `MERGE` keyed by pipeline, day and run id, so task retries update it).
It tracks the failed files (`FAILED_FILES`, `FAILED_FILE_RATE`, `FAILED_BYTES`, `FAILED_BYTE_RATE`,
`MISSING_FILES` with each file's error), completeness (`IS_COMPLETE`), the COPY's Snowflake query id
(`COPY_QUERY_ID`, for `COPY_HISTORY`) and what is still open from earlier days (`UNRESOLVED_FAILED_FILES`,
`OLDEST_UNRESOLVED_FAILURE_AT`); notifications repeat the open backlog, so an old unfixed failure is not
forgotten. Infrastructure failures (after the last retry) also leave a `FAILED` row, when Snowflake is reachable.

**Late files.** Each run also looks at the previous `INGESTION_LOOKBACK_DAYS` (default 2; 0 = off) days that were
already checked. A file that is neither loaded nor a known failure arrived late: that day is reprocessed by a
`late__<day>__<time>` run of the same DAG (the normal path: COPY loads only the new files, then checks, audit,
asset). Known failures are not retried daily; they stay in `UNRESOLVED_LOAD_FAILURES` until fixed.

**Reprocess a day** after the cause is fixed (e.g. the corrected file is in S3 under the same name):
```bash
task dag:reprocess -- 2026-12-10        # the landing day to reprocess
```
COPY skips the files already loaded and retries the rest, so only the missing files are loaded; the new
`LOAD_AUDIT` row shows `PASSED` and the downstream asset fires. Files still waiting for a fix, oldest first:
```sql
SELECT LANDING_DATE, FILE_NAME, LOAD_ERROR, FIRST_FAILED_AT
FROM GROVER_RAW.OPERATIONAL_EVENTS.UNRESOLVED_LOAD_FAILURES
ORDER BY FIRST_FAILED_AT;
```
`task test:integration` proves the corrupted-file path against your real S3 + Snowflake: one corrupt file among
good ones is skipped whole, the good ones load (a malformed JSON line in them is kept as raw text), and after
re-delivery a rerun loads only the fixed file. It also runs the audit `MERGE` twice (one row) and the lookback and
unresolved-failures queries in Snowflake.

A failed file that is **deleted** from S3 instead of fixed is no longer listed, so it drops out of the backlog at
the next check of that day.

## Known limitations & next steps

- **Snowpipe path not implemented.** Designed in ADR 0004/0005: S3 event notifications → Snowpipe into a separate
  raw table, Airflow only checks `COPY_HISTORY`. It needs the S3 → SQS notification in `infra/terraform/s3_integration`.
- **Late files older than the lookback** (default 2 days) need `task dag:reprocess -- <day>`.
- **A file rewritten under the same name with new content** is loaded again (new checksum), so its lines appear
  twice in raw. The dbt dedup on `event_id` covers it; the audit could flag it explicitly.
- **Duplicates are counted within a landing day only**, not across days (dbt handles both).
- **Alerting is one message per run, not yet a paging workflow.** Production next steps: deduplicate repeated
  warnings for the same unresolved files, escalate failures still unresolved after 24 h (the age is already in
  `OLDEST_UNRESOLVED_FAILURE_AT`), send a recovery message when a failed day becomes complete, and alert when an
  expected day stays `NO_DATA` (per-source delivery calendar, see *Failures and recovery*).
- **Integration tests run locally only** (`task test:integration`, needs your cloud setup). Next step: run them
  and the DAG in CI against a per-PR zero-copy clone of `GROVER_RAW`
  ([ADR 0018](docs/decisions/0018-dev-databases-zero-copy-clones.md)).
- **The file list travels through XCom** — fine for hundreds of files a day; at much larger volumes the check
  would read `COPY_HISTORY` instead.
- **Many tiny files** cost per-file overhead (especially with Snowpipe); at scale, compact them upstream.

## Assumption vs reality

The brief delivers all lifecycle events (orders, payments, shipments, returns, buyouts) through **one** S3 feed,
and this solution implements exactly that: `GROVER_RAW.OPERATIONAL_EVENTS`. **In reality these events come from
separate systems** — the order service, a payment provider, carriers, the warehouse, the ERP — each with its own
format, delivery mechanism, SLA and owner, and each would land in **its own raw schema** (`ORDER_SERVICE`,
`STRIPE`, `DHL`, `WMS`, `SAP`, …), integrated later in dbt. The pipeline is designed so that each such S3 feed can
become one more config entry (a DAG factory: one generated DAG per feed, the same tested code); today it serves
this one feed. Details: [ADR 0017](docs/decisions/0017-real-world-source-topology.md).

**Infrastructure is created, not handed over.** The brief asks for an Airflow stack that starts "with zero
friction"; I applied that to the whole setup. Your sandbox may already have an S3 bucket, a Snowflake database and
maybe a storage integration, but I can't know which objects and permissions exist there. Discovering them,
debugging a missing grant, or building if-else paths to reuse whatever is there would be guesswork outside this
assignment. So the setup creates everything it needs with Terraform: one predictable path that is known to work,
and is torn down again with *Clean up*. That keeps the focus on the data engineering (the DAG, incremental
loading, failure handling). Reusing existing resources is still possible: set their names in `.env`
(`S3_BUCKET`, `AIRFLOW_SF_*`, `INGESTION_STORAGE_INTEGRATION`) and give Airflow's role usage on the warehouse,
database and integration, plus the right to create tables, views, file formats and stages in its schema.

## Design decisions

Why Python 3.12 + Airflow 3.3.1 and not newer: it is the newest runtime **Amazon MWAA** offers (no Python
3.13/3.14 there), so local development matches production ([ADR 0011](docs/decisions/0011-runtime-versions-match-mwaa.md)).

| # | Decision | Why (short) |
|---|---|---|
| [0001](docs/decisions/0001-uv-workspace-monorepo.md) | uv workspace monorepo | isolated deps per image, one lockfile & toolchain |
| [0002](docs/decisions/0002-file-format-ndjson.md) | NDJSON source files | self-describing, per-line error isolation, native VARIANT load |
| [0003](docs/decisions/0003-s3-layout-and-naming.md) | `dt=YYYY-MM-DD/<random>` layout | day-scoped loads without full scans; names never parsed |
| [0004](docs/decisions/0004-two-load-paths.md) | COPY INTO (built) **and** Snowpipe (designed) | deterministic/backfillable path + event-driven production path |
| [0005](docs/decisions/0005-raw-per-path-shared-core.md) | raw table per load path | independent load metadata → no double loads |
| [0006](docs/decisions/0006-raw-layer-variant-with-lineage.md) | VARIANT + lineage columns | schema-drift tolerant, traceable, replayable |
| [0007](docs/decisions/0007-incremental-idempotent-loading.md) | incremental + idempotent, edge cases | safe reruns/backfills, late files, bad records |
| [0008](docs/decisions/0008-infrastructure-as-code.md) | Terraform for wiring, SQL for tables | reproducible IAM/integration dance |
| [0009](docs/decisions/0009-airflow-local-stack.md) | Airflow 3, LocalExecutor, stock image | zero-friction local stack |
| [0010](docs/decisions/0010-testing-strategy.md) | hermetic unit tests in CI; integration + E2E run locally | fast CI without cloud creds |
| [0011](docs/decisions/0011-runtime-versions-match-mwaa.md) | Python 3.12 + Airflow 3.3.1 | what we test is what MWAA runs |
| [0012](docs/decisions/0012-task-runner-taskfile.md) | Taskfile | readable YAML, same commands locally and in CI |
| [0013](docs/decisions/0013-environments-and-promotion.md) | ci / dev / staging / prod, trunk-based | shared Airflow runtime needs a release gate |
| [0014](docs/decisions/0014-event-model-rental-lifecycle.md) | rental-subscription event lifecycle | realistic, queryable data with business rules |
| [0015](docs/decisions/0015-generator-design.md) | generator: size-by-construction, seeded, multi-arch image | 2–16 KB guaranteed, reproducible, runs anywhere |
| [0016](docs/decisions/0016-snowflake-naming-and-layout.md) | `<PREFIX>_GROVER_RAW.OPERATIONAL_EVENTS`, pipeline stops at raw | schema = source; business logic belongs in dbt |
| [0017](docs/decisions/0017-real-world-source-topology.md) | **real life: events come from separate systems** | per-source schemas, mechanisms and owners |
| [0018](docs/decisions/0018-dev-databases-zero-copy-clones.md) | *(designed)* dev DB `DEV_IO_GROVER_RAW` as zero-copy clone | realistic dev data in seconds, no storage cost |
| [0019](docs/decisions/0019-snowflake-automation-auth.md) | key-pair service users for Terraform and Airflow | non-interactive, MFA-safe |
| [0020](docs/decisions/0020-aws-landing-and-snowflake-link.md) | hardened bucket, read-only IAM role + storage integration | least privilege, no AWS keys in Airflow |
| [0021](docs/decisions/0021-copy-into-pipeline-design.md) | raw lines + `TRY_PARSE_JSON`, one landing day per run, audited checks | nothing dropped, idempotent reruns, observable |
| [0022](docs/decisions/0022-failure-policy-and-late-files.md) | `SKIP_FILE`, failed-file threshold, `NO_DATA`, lookback via self-trigger, `MERGE` audit | correct, recoverable, completeness signal for downstream |

## Environments & release flow

| Env | Status | What |
|---|---|---|
| ci | implemented | GitHub Actions: lint, types, hermetic unit tests, image build; no cloud tests yet |
| dev | implemented | docker-compose Airflow writing to `GROVER_RAW`; personal zero-copy clones designed ([ADR 0018](docs/decisions/0018-dev-databases-zero-copy-clones.md)) |
| staging | designed | every merge to `main` deploys here → DAG import in the MWAA-equivalent image, E2E run, load checks |
| production | designed | same commit promoted after the staging gate + manual approval → DAGs synced to MWAA, Terraform per env |

The staging gate exists because Airflow is a shared runtime: a provider bump or a change to shared helpers can
break every DAG, not just the one being edited. Details: [ADR 0013](docs/decisions/0013-environments-and-promotion.md).

## Development

```bash
task setup              # uv sync --all-packages + pre-commit install
task check              # ruff, sqlfluff, mypy, unit tests (the Python part of CI)
task test:integration   # real S3 + Snowflake (needs the setup steps; not in CI)
task test -- -k naming  # pass pytest args after --
task --list             # everything else (gen:build, up, dag:test, tf:validate, ...)
```

Built with [Claude Code](https://claude.com/claude-code) as a coding assistant; its project configuration is in
`CLAUDE.md` and `.claude/`.

```
generator/   event generator package, Dockerfile, tests
pipeline/    dags/, sql/{ddl,load,checks}, src/ingestion/, tests/   (runs in the stock Airflow image)
infra/       terraform/{aws,snowflake,s3_integration}, scripts/
docs/        architecture.md, events.md, decisions/
```
