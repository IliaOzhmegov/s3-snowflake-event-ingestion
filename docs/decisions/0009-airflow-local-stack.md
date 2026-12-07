# 0009 — Airflow 3 local stack via Docker Compose

- **Status:** Accepted
- **Date:** 2026-12-07

## Decision
- Official `apache/airflow:3.3.1-python3.12` image (MWAA parity, see 0011), **not extended**: it already ships the
  exact provider versions pinned in `pipeline/pyproject.toml` (amazon 9.34.0, snowflake 6.16.0, common-sql 2.1.0).
  DAGs, SQL and the `ingestion` package are mounted from `pipeline/` (`PYTHONPATH=/opt/airflow/pipeline/src`).
- `LocalExecutor` + Postgres metadata DB (no Celery/Redis) — smallest stack that is still multi-process.
- Connections injected as `AIRFLOW_CONN_*` env vars from `.env` — zero UI clicking.

## Why
"Zero friction" for reviewers: `cp .env.example .env && docker compose up`.

## Consequences
Not a production deployment (that would be MWAA/Astronomer/K8s with secrets backend) — noted in README.
