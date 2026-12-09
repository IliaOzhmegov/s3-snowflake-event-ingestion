# 0018 — Developer databases are zero-copy clones of production

- **Status:** Proposed (designed, not implemented: what I would add next)
- **Date:** 2026-12-07

## Context
Developers need realistic data to build and debug loads and dbt models, without touching production and
without paying for copies. A Terraform "dev environment" per developer would start empty and drift from
production.

## Decision
- Terraform deploys the **production-shaped** raw database `GROVER_RAW` (permanent, 7-day Time Travel), its
  roles, warehouse and Airflow service user (`envs/prod.tfvars`).
- Each developer gets a **zero-copy clone** `<PREFIX>_GROVER_RAW` (e.g. `DEV_IO_GROVER_RAW`), created and
  refreshed on demand by a small task (`task sf:clone PREFIX=DEV_IO`) running as `TERRAFORM_SVC`.
- Terraform owns only the long-lived, shared **developer role** `GROVER_RAW_DEVELOPER` (one role for all
  developer clones, granted to developers); the clone itself is disposable and deliberately *not* in Terraform state —
  refreshing would otherwise mean destroy/recreate and constant drift.
- The local Airflow stack writes to **`GROVER_RAW`** (acting as production). What exists today: Terraform
  already creates `GROVER_RAW_DEVELOPER` (granted to you; it reads `GROVER_RAW` through the reader role).

## What the clone task must handle (Snowflake specifics)
| Gotcha | Handling |
|---|---|
| A cloned pipe watches the same S3 path → the clone would ingest production files | all pipes in the clone are dropped |
| Child objects keep their source grants → production roles could access the clone | ownership of every schema/object transferred to the developer role with `REVOKE CURRENT GRANTS`; copied future grants revoked |
| Grants on the database itself are not cloned | database ownership granted to the developer role |
| COPY INTO load metadata is not cloned | documented: COPY in a clone may re-load files the source already loaded — fine for dev |
| Storage cost | none until data diverges; 1-day Time Travel on the clone |

## Consequences
- A refresh takes seconds regardless of data volume; developers always start from production state.
- The same mechanism powers the staging gate (0013): CI clones `GROVER_RAW` per PR, runs the DAG + dbt tests
  against the clone, and drops it.
- Clones are owned by people, not Terraform — they must be cleaned up (in a real setup: a scheduled task
  dropping clones older than N days).
