# S3 → Snowflake event ingestion

Re-architecture of a legacy *full-scan + overwrite* pipeline into an **incremental, idempotent** ingestion of
small operational event files from AWS S3 into Snowflake, orchestrated by Apache Airflow.

> 🚧 Work in progress — sections marked *(TBD)* are filled as each phase lands.

## Components

| Component | Path | What it is |
|---|---|---|
| Mock data generator | [`generator/`](generator/) | Python CLI + public Docker image writing tens of 2–16 KB NDJSON event files per day (last 3 days) to S3 |
| Ingestion pipeline | [`pipeline/`](pipeline/) | Airflow DAG `events_copy_into` (COPY INTO), SQL, helpers. Snowpipe path: designed, not implemented yet |
| Airflow stack | [`docker-compose.yaml`](docker-compose.yaml) | Local Airflow 3 (LocalExecutor + Postgres) |
| Infrastructure | [`infra/terraform/`](infra/terraform/) | `aws` (S3 bucket), `snowflake` (database, roles, users), `s3_integration` (IAM role + storage integration) |
| Decisions | [`docs/decisions/`](docs/decisions/) | ADRs explaining *why* for every choice |

Architecture diagram: [`docs/architecture.md`](docs/architecture.md). Event contract: [`docs/events.md`](docs/events.md).

## Requirements

| Tool | Version | Needed for |
|---|---|---|
| Docker (Desktop / OrbStack) + Compose v2 | recent | running the generator image and the Airflow stack |
| AWS account | — | S3 bucket + IAM role (Snowflake access) |
| Snowflake account | trial is fine | target warehouse; role able to create integrations (ACCOUNTADMIN for setup) |
| Terraform | ≥ 1.6 | *optional* — provisions the infra; manual SQL fallback documented |
| uv | ≥ 0.5 | *development only* — Python 3.12 env, lint, tests |
| Task (go-task) | ≥ 3.40 | *development only* — `brew install go-task`; all dev/CI commands |

**Why Python 3.12 + Airflow 3.3.1 (not newer):** it's an Amazon MWAA restriction — 3.3.1 on Python 3.12 is the
newest runtime MWAA offers, and it has no Python 3.13/3.14 runtime. We develop on exactly what production runs. Why: [ADR 0011](docs/decisions/0011-runtime-versions-match-mwaa.md).

## Quickstart

1. `cp .env.example .env` and fill in the Snowflake account, `S3_BUCKET` and AWS credentials/profile.
2. Infrastructure (bucket, Snowflake database/roles/users, S3 ↔ Snowflake integration):
   `task sf:bootstrap-sql` (run once in Snowsight) → `task sf:plan && task sf:apply` →
   `task aws:plan && task aws:apply` → `task link:plan && task link:apply`. Details in each `infra/terraform/*/README.md`.
   *(A SQL-only setup for reviewers without Terraform is being added.)*
3. Generate source data: `docker run --rm --env-file .env <dockerhub-user>/grover-event-generator:latest`
   (options and other credential styles: [generator/README.md](generator/README.md)).
4. Start Airflow: `task up` (= `docker compose up -d`) → http://localhost:8080, login `airflow` / `airflow`.
5. Unpause **`events_copy_into`**: catch-up runs one landing day per run from `INGESTION_START_DATE`; days without
   files are *skipped*, days with files are loaded and checked. Or run one day directly:
   `task dag:test -- 2026-12-05` (processes `dt=2026-12-04`, see ADR 0021 for the date semantics).

## Assumption vs reality

The brief delivers all lifecycle events (orders, payments, shipments, returns, buyouts) through **one** S3 feed,
and this solution implements exactly that: `GROVER_RAW.OPERATIONAL_EVENTS`. **In reality these events come from
separate systems** — the order service, a payment provider, carriers, the warehouse, the ERP — each with its own
format, delivery mechanism, SLA and owner, and each would land in **its own raw schema** (`ORDER_SERVICE`,
`STRIPE`, `DHL`, `WMS`, `SAP`, …), integrated later in dbt. The pipeline is built so that each such S3 feed is one
more config entry. Details: [ADR 0017](docs/decisions/0017-real-world-source-topology.md).

## Design summary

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
| [0009](docs/decisions/0009-airflow-local-stack.md) | Airflow 3, LocalExecutor, env connections | zero-friction local stack |
| [0010](docs/decisions/0010-testing-strategy.md) | hermetic unit tests + integration + E2E | fast CI without cloud creds |
| [0011](docs/decisions/0011-runtime-versions-match-mwaa.md) | Python 3.12 + Airflow 3.3.1 | what we test is what MWAA runs |
| [0012](docs/decisions/0012-task-runner-taskfile.md) | Taskfile | readable YAML, same commands locally and in CI |
| [0013](docs/decisions/0013-environments-and-promotion.md) | ci / dev / staging / prod, trunk-based: `main` → staging gate → approved prod | shared Airflow runtime needs a release gate |
| [0014](docs/decisions/0014-event-model-rental-lifecycle.md) | rental-subscription event lifecycle | realistic, queryable data with business rules |
| [0015](docs/decisions/0015-generator-design.md) | generator: size-by-construction, seeded, multi-arch image | 2–16 KB guaranteed, reproducible, runs anywhere |
| [0016](docs/decisions/0016-snowflake-naming-and-layout.md) | `<PREFIX>_GROVER_RAW.OPERATIONAL_EVENTS`, pipeline stops at raw | schema = source; business logic belongs in dbt |
| [0017](docs/decisions/0017-real-world-source-topology.md) | **real life: events come from separate systems** | per-source schemas, mechanisms and owners; how this pipeline generalises |
| [0018](docs/decisions/0018-dev-databases-zero-copy-clones.md) | `GROVER_RAW` via Terraform, dev DB `DEV_IO_GROVER_RAW` as zero-copy clone | realistic dev data in seconds, no storage cost, no drift |
| [0019](docs/decisions/0019-snowflake-automation-auth.md) | key-pair service users for Terraform and Airflow | non-interactive, MFA-safe; browser SSO needs a SAML IdP |
| [0020](docs/decisions/0020-aws-landing-and-snowflake-link.md) | hardened landing bucket, read-only IAM role + storage integration in a separate stack | least privilege, no AWS keys in Airflow, one-apply trust setup |
| [0021](docs/decisions/0021-copy-into-pipeline-design.md) | raw lines + `TRY_PARSE_JSON`, one landing day per run, audited checks | nothing dropped, idempotent reruns, observable in Snowflake |

## Development

```bash
task setup              # uv sync --all-packages + pre-commit install
task check              # ruff, sqlfluff, mypy, pytest (exactly what CI runs)
task test -- -k naming  # pass pytest args after --
task --list             # everything else (gen:build, up, tf:validate, ...)
```

## Repository layout

```
generator/   event generator package, Dockerfile, tests
pipeline/    dags/, sql/{ddl,load,checks}, src/ingestion/, tests/   (runs in the stock Airflow image)
pipeline/    dags/, sql/{ddl,load,transform,checks}, src/ingestion/, tests/
infra/       terraform/{aws,snowflake}
docs/        architecture.md, decisions/
```

## Verification

In Snowsight (role `GROVER_RAW_READER` or `SYSADMIN`, database `GROVER_RAW`, schema `OPERATIONAL_EVENTS`):

```sql
-- One audit row per DAG run: what was listed, loaded and found, and the verdict
SELECT LANDING_DATE, FILES_LISTED, FILES_LOADED_THIS_RUN, FILES_IN_TABLE, ROWS_TOTAL,
       ROWS_MALFORMED, DUPLICATE_EVENTS, LATE_EVENTS, STATUS, MESSAGES
FROM LOAD_AUDIT ORDER BY CHECKED_AT DESC;

-- Raw events per landing day and type (NULL type = malformed line, kept on purpose)
SELECT _LANDING_DATE, PAYLOAD:event_type::STRING AS EVENT_TYPE, COUNT(*)
FROM LIFECYCLE_EVENTS_COPY GROUP BY 1, 2 ORDER BY 1, 2;

-- Malformed lines with their source file and line number
SELECT * FROM LIFECYCLE_EVENTS_LOAD_ERRORS LIMIT 20;
```

**Idempotency:** rerun any day (clear the task or `task dag:test -- <date>`): the audit shows
`FILES_LOADED_THIS_RUN = 0` and the raw row count does not change.

## Environments & release flow

| Env | Status | What |
|---|---|---|
| ci | implemented | GitHub Actions: lint, types, hermetic unit tests, image builds |
| dev | implemented | docker-compose Airflow; Snowflake dev DB `DEV_IO_GROVER_RAW` = zero-copy clone of `GROVER_RAW` (`task sf:clone`) |
| staging | designed | every merge to `main` auto-deploys here → DAG import in the MWAA-equivalent image, integration + E2E tests, DQ checks |
| production | designed | same commit promoted after the staging gate + manual approval → sync DAGs to MWAA, Terraform per env |

The staging gate exists because Airflow is a shared runtime: a provider bump or a change to shared helpers can
break every DAG, not just the one being edited. Details: [ADR 0013](docs/decisions/0013-environments-and-promotion.md).

## Production considerations *(TBD)*
