# S3 → Snowflake event ingestion

Re-architecture of a legacy *full-scan + overwrite* ingestion into an **incremental, idempotent, audited** load of
small operational event files from AWS S3 into Snowflake, orchestrated by Apache Airflow.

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

After installing Task, every step is one [Task](https://taskfile.dev) command (`task --list` shows all; each task is a few readable
lines in [`Taskfile.yml`](Taskfile.yml) if you prefer to run the commands by hand).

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
git clone git@github.com:IliaOzhmegov/s3-snowflake-event-ingestion.git
cd s3-snowflake-event-ingestion
```

### 3. Configure `.env`
```bash
cp .env.example .env
```
Fill in:
- `AWS_PROFILE` (your AWS SSO profile),
- `AWS_DEFAULT_REGION` (the region of your Snowflake account),
- `SNOWFLAKE_ORGANIZATION_NAME`,
- `SNOWFLAKE_ACCOUNT_NAME` (your account identifier is `<org>-<account>`),
- `SNOWFLAKE_ADMIN_USER` (your Snowflake login; gets the developer role).
Leave `S3_BUCKET` empty for now; you set it in *Create AWS infrastructure*.


```bash
vim .env # or any other text editor of your liking
```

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
run per landing day since `INGESTION_START_DATE` (default `2026-12-01`): days without files are **skipped**, days
with files are **loaded and checked**. Tip: set `INGESTION_START_DATE` in `.env` to the first day the generator
wrote (3 days ago) to avoid a long tail of empty catch-up runs. To load one day directly:
`task dag:test -- <YYYY-MM-DD of the next day>`, e.g. `task dag:test -- 2026-12-06` loads landing day `dt=2026-12-05`.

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
**Idempotency check:** rerun any day (clear its tasks in the UI). The new audit row shows
`FILES_LOADED_THIS_RUN = 0` and the table's row count does not change.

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
2. [`pipeline/dags/events_copy_into.py`](pipeline/dags/events_copy_into.py) — the DAG: 5 tasks
3. [`pipeline/src/ingestion/checks.py`](pipeline/src/ingestion/checks.py) — what fails a run, what warns
4. [`generator/src/event_generator/generator.py`](generator/src/event_generator/generator.py) — 2–16 KB files by construction
5. [ADR 0021](docs/decisions/0021-copy-into-pipeline-design.md) and [ADR 0007](docs/decisions/0007-incremental-idempotent-loading.md) — design and edge cases

**Status**

| | Status |
|---|---|
| Mock data generator + Docker image | ✅ built, 36 tests, public on Docker Hub: [`iliaozhmegovtech/grover-event-generator`](https://hub.docker.com/r/iliaozhmegovtech/grover-event-generator) (amd64 + arm64) |
| COPY INTO pipeline (`events_copy_into`) + docker-compose Airflow | ✅ built, 35 tests, verified on real S3 + Snowflake (first load + idempotent rerun) |
| Infrastructure as code (Terraform: S3, Snowflake, S3 ↔ Snowflake link) | ✅ applied and verified |
| CI (lint, types, tests, image build) | ✅ configured |
| Snowpipe auto-ingest path | 📐 designed ([ADR 0004](docs/decisions/0004-two-load-paths.md)), not implemented |
| Staging / production promotion | 📐 designed ([ADR 0013](docs/decisions/0013-environments-and-promotion.md)) |

**Core vs. extras.** The brief's deliverables are the generator, the DAG, docker-compose, tests and this README.
Terraform is what the setup steps use to create the S3 bucket, the Snowflake objects and the link between them.
Everything else — decision records, dev clones, multi-account AWS — is production context I'd expect in a real
data platform; each piece is explained in one short ADR and can be skipped.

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

```
generator ──▶ s3://<bucket>/events/dt=<landing day>/<random name>        (NDJSON, 2–16 KB, unpredictable names)
                         │  storage integration (read-only IAM role)
Airflow: events_copy_into, daily at 01:00 UTC, one landing day per run
  resolve_date → ensure_objects → list_landing_files → copy_into → check_and_audit
                         ▼
GROVER_RAW.OPERATIONAL_EVENTS
  LIFECYCLE_EVENTS_COPY          raw line + parsed VARIANT + file lineage, append-only
  LIFECYCLE_EVENTS_LOAD_ERRORS   view: malformed lines
  LOAD_AUDIT                     one row per run
                         ▼
(out of scope) dbt: dedup on event_id, typing, business rules
```

**Edge cases**

| Case | Handling |
|---|---|
| Day with no files | `LIST` is empty → run **skipped**, not failed |
| Rerun / retry / backfill | COPY skips already-loaded files; `catchup=True`; `landing_date` param for manual reloads |
| Malformed JSON lines | stored raw with `PAYLOAD = NULL`, listed in `LIFECYCLE_EVENTS_LOAD_ERRORS`; run **fails** above 5 % |
| Duplicate deliveries (same `event_id`) | kept in raw (that's what the source sent), counted; deduplicated in dbt |
| Late events (event date < landing date) | loaded normally, counted |
| File listed in S3 but missing in the table | run **fails** |
| Files outside 2–16 KB | **warning** |
| Schema drift | `VARIANT` — new or changed fields never break the load |

## Known limitations & next steps

- **Snowpipe path not implemented.** Designed in ADR 0004/0005: S3 event notifications → Snowpipe into a separate
  raw table, Airflow only checks `COPY_HISTORY`. It needs the S3 → SQS notification in `infra/terraform/s3_integration`.
- **Files added to an already-processed day** are only loaded by rerunning that day. Next step: a lookback that
  re-runs COPY for the previous N days (cheap — already-loaded files are skipped).
- **A file rewritten under the same name with new content** is loaded again (new checksum), so its lines appear
  twice in raw. The dbt dedup on `event_id` covers it; the audit could flag it explicitly.
- **Duplicates are counted within a landing day only**, not across days (dbt handles both).
- **No alerting yet:** failures and empty days are visible in Airflow and `LOAD_AUDIT`, but nothing pages anyone.
  Next step: `on_failure_callback` to Slack, and an alert when an expected day stays empty.
- **No automated integration tests:** the real-cloud run is manual (`task dag:test`). Next step: run the DAG in CI
  against a per-PR zero-copy clone of `GROVER_RAW` ([ADR 0018](docs/decisions/0018-dev-databases-zero-copy-clones.md)).
- **The file list travels through XCom** — fine for hundreds of files a day; at much larger volumes the check
  would read `COPY_HISTORY` instead.
- **Many tiny files** cost per-file overhead (especially with Snowpipe); at scale, compact them upstream.

## Assumption vs reality

The brief delivers all lifecycle events (orders, payments, shipments, returns, buyouts) through **one** S3 feed,
and this solution implements exactly that: `GROVER_RAW.OPERATIONAL_EVENTS`. **In reality these events come from
separate systems** — the order service, a payment provider, carriers, the warehouse, the ERP — each with its own
format, delivery mechanism, SLA and owner, and each would land in **its own raw schema** (`ORDER_SERVICE`,
`STRIPE`, `DHL`, `WMS`, `SAP`, …), integrated later in dbt. The pipeline is built so that each such S3 feed is one
more config entry. Details: [ADR 0017](docs/decisions/0017-real-world-source-topology.md).

**Infrastructure is created, not handed over.** You may already have an S3 bucket and a Snowflake database and
would rather just fill in a few variables than run anything as `ACCOUNTADMIN`. I can't know in advance which
objects and permissions your accounts have, so the setup creates everything it needs from scratch with
Terraform: one predictable path, torn down again with *Clean up*. This keeps the focus on the data engineering
parts (the DAG, incremental loading, edge cases). Pointing the pipeline at existing resources instead means
setting their names in `.env` (`S3_BUCKET`, `AIRFLOW_SF_*`, `INGESTION_STORAGE_INTEGRATION`) and giving Airflow's
role usage on the warehouse, database and integration plus the right to create tables, views, file formats and
stages in its schema.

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
| [0010](docs/decisions/0010-testing-strategy.md) | hermetic unit tests + manual E2E | fast CI without cloud creds |
| [0011](docs/decisions/0011-runtime-versions-match-mwaa.md) | Python 3.12 + Airflow 3.3.1 | what we test is what MWAA runs |
| [0012](docs/decisions/0012-task-runner-taskfile.md) | Taskfile | readable YAML, same commands locally and in CI |
| [0013](docs/decisions/0013-environments-and-promotion.md) | ci / dev / staging / prod, trunk-based | shared Airflow runtime needs a release gate |
| [0014](docs/decisions/0014-event-model-rental-lifecycle.md) | rental-subscription event lifecycle | realistic, queryable data with business rules |
| [0015](docs/decisions/0015-generator-design.md) | generator: size-by-construction, seeded, multi-arch image | 2–16 KB guaranteed, reproducible, runs anywhere |
| [0016](docs/decisions/0016-snowflake-naming-and-layout.md) | `<PREFIX>_GROVER_RAW.OPERATIONAL_EVENTS`, pipeline stops at raw | schema = source; business logic belongs in dbt |
| [0017](docs/decisions/0017-real-world-source-topology.md) | **real life: events come from separate systems** | per-source schemas, mechanisms and owners |
| [0018](docs/decisions/0018-dev-databases-zero-copy-clones.md) | dev DB `DEV_IO_GROVER_RAW` as zero-copy clone | realistic dev data in seconds, no storage cost |
| [0019](docs/decisions/0019-snowflake-automation-auth.md) | key-pair service users for Terraform and Airflow | non-interactive, MFA-safe |
| [0020](docs/decisions/0020-aws-landing-and-snowflake-link.md) | hardened bucket, read-only IAM role + storage integration | least privilege, no AWS keys in Airflow |
| [0021](docs/decisions/0021-copy-into-pipeline-design.md) | raw lines + `TRY_PARSE_JSON`, one landing day per run, audited checks | nothing dropped, idempotent reruns, observable |

## Environments & release flow

| Env | Status | What |
|---|---|---|
| ci | implemented | GitHub Actions: lint, types, hermetic unit tests, image build |
| dev | implemented | docker-compose Airflow; Snowflake dev DB `DEV_IO_GROVER_RAW` = zero-copy clone of `GROVER_RAW` (`task sf:clone`) |
| staging | designed | every merge to `main` deploys here → DAG import in the MWAA-equivalent image, E2E run, load checks |
| production | designed | same commit promoted after the staging gate + manual approval → DAGs synced to MWAA, Terraform per env |

The staging gate exists because Airflow is a shared runtime: a provider bump or a change to shared helpers can
break every DAG, not just the one being edited. Details: [ADR 0013](docs/decisions/0013-environments-and-promotion.md).

## Development

```bash
task setup              # uv sync --all-packages + pre-commit install
task check              # ruff, sqlfluff, mypy, pytest (exactly what CI runs)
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
