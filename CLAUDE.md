# CLAUDE.md

Incremental, idempotent ingestion of small (2–16 KB) operational event files from AWS S3 into Snowflake,
orchestrated by Airflow. The repository is public: never commit secrets, account identifiers or personal data.

## Components
- `generator/` — uv workspace member `event-generator` (module `event_generator`). Writes tens of event files
  per day for the last N days to `s3://$S3_BUCKET/$S3_PREFIX/dt=YYYY-MM-DD/<random name>`. Shipped as a
  public Docker Hub image (`generator/Dockerfile`).
- `pipeline/` — uv workspace member `ingestion`. `dags/` (Airflow DAGs), `sql/` (all SQL, jinja-templated),
  `src/ingestion/` (helpers). Two load paths: `events_copy_into` (Airflow-driven COPY INTO) and
  `events_snowpipe` (Snowpipe auto-ingest; Airflow monitors + transforms).
- `docker-compose.yaml` (root) — local Airflow 3 stack.
- `infra/terraform/` — three stacks applied in order: `aws` (landing bucket), `snowflake` (database, schema, warehouse,
  roles, users), `s3_integration` (IAM role + storage integration; reads both via remote state). Schema objects
  (tables, file format, stage, pipe) are SQL in `pipeline/sql/ddl`.
- `docs/decisions/` — ADRs. `docs/architecture.md` — data flow.

## Commands
Task runner is [Taskfile](https://taskfile.dev) (`Taskfile.yml`); CI calls the same tasks. `task --list` shows all.
- `task setup` — `uv sync --all-packages` + pre-commit hooks (Python 3.12, lockfile `uv.lock`)
- `task lint` / `task fmt` / `task typecheck` / `task test` / `task check` (= CI)
- `task test -- generator/tests` — pass pytest args after `--`; `task test:integration` for real-cloud tests
- `task up` / `task down` (Airflow at :8080, airflow/airflow), `task dag:test -- <logical date>`
- `task gen:build`, `task tf:fmt`, `task tf:validate`, `task lint:docker`, `task sf:*` / `task aws:*` / `task link:*` (infra)

## Conventions
- **Runtime parity with Amazon MWAA**: Python 3.12, Airflow 3.3.1, providers pinned from Airflow's
  constraints file (ADR 0011). Bump Airflow + providers + constraints together, never one package alone.
- **Every architectural or tooling choice gets an ADR** in `docs/decisions/NNNN-kebab-title.md`
  (copy `0000-template.md`), and is linked from the README's decisions table.
- SQL lives in `pipeline/sql/**.sql`, never inline in DAGs. Snowflake dialect, UPPERCASE keywords/identifiers
  (sqlfluff enforces). DDL is idempotent (`CREATE ... IF NOT EXISTS` / `CREATE OR ALTER`).
- Loads must be incremental and idempotent: scope by logical date (`{{ ds }}`), rely on Snowflake load
  metadata. Never full-overwrite target tables.
- The pipeline stops at the raw layer (append-only, VARIANT + lineage). No business logic or dedup in
  ingestion — that's dbt (ADR 0016).
- Snowflake naming: `<PREFIX>_GROVER_RAW.<SOURCE>.<TABLE>`. Demo deploys production-shaped `GROVER_RAW`
  (Airflow writes here); personal dev DB `DEV_IO_GROVER_RAW` is a zero-copy clone via `task sf:clone` (ADR 0018). Schemas = source, never ingestion mechanism.
  This assessment's feed is `OPERATIONAL_EVENTS`; real-world per-source layout is ADR 0017.
- UTC everywhere (partitions, timestamps, Airflow schedules).
- No secrets in the repo: config via env vars / `.env` (see `.env.example`); Airflow connections via
  `AIRFLOW_CONN_*`. Don't read `.env` or tfstate.
- Ruff (line length 100) and sqlfluff must pass; a PostToolUse hook runs ruff on edited Python files.
- Unit tests must not hit the network (use moto for S3); real-cloud tests are `@pytest.mark.integration`.
- Trunk-based: short-lived `feature/*` branches → PR into `main`; `main` → staging gate → approved prod (ADR 0013).
- Ask before: `docker push`, `terraform apply/destroy`, deleting S3 objects, `git push`.
