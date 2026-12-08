# S3 → Snowflake event ingestion

Re-architecture of a legacy *full-scan + overwrite* ingestion into an **incremental, idempotent, audited** load of
small operational event files from AWS S3 into Snowflake, orchestrated by Apache Airflow.

## Before you start

To run the pipeline end to end you need the following. `task doctor` (step 0) checks everything that can
be checked from your machine.

| You need | For |
|---|---|
| [Task](https://taskfile.dev/installation/): `brew install go-task` (macOS) or `sh -c "$(curl -fsSL https://taskfile.dev/install.sh)" -- -d -b ~/.local/bin` | running every step below |
| Docker with Compose v2, ~4 GB RAM for Docker, port 8080 free | generator image + Airflow stack |
| AWS CLI v2, credentials allowed to create an S3 bucket and an IAM role | landing bucket + the role Snowflake assumes |
| A Snowflake account where you can use `ACCOUNTADMIN` once (a trial works) | database, roles, Airflow's user, storage integration |
| `openssl` (preinstalled on macOS/Linux) | Airflow's key pair for Snowflake |
| *Optional:* Terraform ≥ 1.6 | only for the Terraform setup path |

## Run it end to end

Every step is one [Task](https://taskfile.dev) command (`task --list` shows all; each task is a few readable
lines in [`Taskfile.yml`](Taskfile.yml) if you prefer to run the commands by hand).

### 0. Check prerequisites
```bash
task doctor
```
Read-only. Checks Docker (running, Compose v2, memory), port 8080, AWS CLI v2 and working credentials, `openssl`
and the optional tools; prints ✔ / ✘ with a hint for anything missing.

### 1. Configure
```bash
cp .env.example .env
```
Fill in: `S3_BUCKET` (a new, globally unique bucket name), `AWS_DEFAULT_REGION` (the region of your Snowflake
account), `SNOWFLAKE_ORGANIZATION_NAME` and `SNOWFLAKE_ACCOUNT_NAME` (your account identifier is `<org>-<account>`),
and AWS credentials: either `AWS_PROFILE` (SSO/profile) or `AWS_ACCESS_KEY_ID` / `AWS_SECRET_ACCESS_KEY`.
**On Linux** also set `AIRFLOW_UID=$(id -u)` so the Airflow containers can read the key file in `.secrets/`.

### 2. Link S3 and Snowflake (one time) — pick one
**Manual, no Terraform (≈ 10 min)** — details in [`infra/manual/README.md`](infra/manual/README.md):
```bash
task manual:bucket            # private landing bucket S3_BUCKET
task manual:snowflake-sql     # prints the setup SQL with your bucket, AWS account and Airflow's public key filled in
```
Run the printed SQL as `ACCOUNTADMIN` in a Snowsight worksheet. Its last statement (`DESC INTEGRATION`) shows
`STORAGE_AWS_IAM_USER_ARN` and `STORAGE_AWS_EXTERNAL_ID`; pass them on:
```bash
task manual:iam-role IAM_USER_ARN=<STORAGE_AWS_IAM_USER_ARN> EXTERNAL_ID=<STORAGE_AWS_EXTERNAL_ID>
```

**Terraform (production path):** `task sf:bootstrap-sql` (run once in Snowsight) → `task sf:plan && task sf:apply`
→ `task aws:plan && task aws:apply` → `task link:plan && task link:apply`. See `infra/terraform/*/README.md`.

### 3. Generate source data
```bash
task gen:run                  # pulls iliaozhmegovtech/grover-event-generator:latest and runs it with .env
```
Writes 20–60 files per day for the last 3 complete days (UTC) to `s3://$S3_BUCKET/events/dt=YYYY-MM-DD/`,
including a few malformed lines, duplicate deliveries and late events on purpose. Options go after `--`
(e.g. `task gen:run -- --seed 42`); all options: [`generator/README.md`](generator/README.md).

### 4. Start Airflow and load
```bash
task up                       # docker compose up -d
```
Open http://localhost:8080 (login `airflow` / `airflow`) and **unpause `events_copy_into`**. Catch-up creates one
run per landing day since `INGESTION_START_DATE` (default `2026-12-01`): days without files are **skipped**, days
with files are **loaded and checked**. Tip: set `INGESTION_START_DATE` in `.env` to the first day the generator
wrote (3 days ago) to avoid a long tail of empty catch-up runs. To load one day directly:
`task dag:test -- <YYYY-MM-DD of the next day>`, e.g. `task dag:test -- 2026-12-06` loads landing day `dt=2026-12-05`.

### 5. Verify
In Snowsight (`GROVER_RAW.OPERATIONAL_EVENTS`):
```sql
-- One row per DAG run: listed vs loaded files, rows, malformed / duplicate / late events, verdict
SELECT LANDING_DATE, FILES_LISTED, FILES_LOADED_THIS_RUN, FILES_IN_TABLE, ROWS_TOTAL,
       ROWS_MALFORMED, DUPLICATE_EVENTS, LATE_EVENTS, STATUS, MESSAGES
FROM LOAD_AUDIT ORDER BY CHECKED_AT DESC;

-- Events per landing day and type (NULL type = malformed line, kept on purpose)
SELECT _LANDING_DATE, PAYLOAD:event_type::STRING AS EVENT_TYPE, COUNT(*)
FROM LIFECYCLE_EVENTS_COPY GROUP BY 1, 2 ORDER BY 1, 2;

-- Malformed lines with their source file and line number
SELECT * FROM LIFECYCLE_EVENTS_LOAD_ERRORS LIMIT 20;
```
**Idempotency check:** rerun any day (clear its tasks in the UI). The new audit row shows
`FILES_LOADED_THIS_RUN = 0` and the table's row count does not change.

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
Everything else — Terraform, decision records, dev clones, multi-account AWS — is production context I'd expect
in a real data platform; each piece is explained in one short ADR and can be skipped.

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
infra/       terraform/{aws,snowflake,s3_integration}, manual/ (no-Terraform setup), scripts/
docs/        architecture.md, events.md, decisions/
```
