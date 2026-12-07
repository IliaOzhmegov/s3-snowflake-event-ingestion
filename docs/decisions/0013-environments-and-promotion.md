# 0013 — Environments and trunk-based promotion (ci → dev → staging → production)

- **Status:** Accepted (ci + dev implemented; staging + production designed and documented)
- **Date:** 2026-12-07

## Context
Airflow code is a shared runtime: a provider bump, a change in shared helpers, or a broken import can take
down every DAG in the environment, not just the one being changed. Grover's real platform (many DAGs,
~30 data champions contributing) needs a gate between "merged" and "running in production".

## Environments
| Env | Where | Purpose | Data |
|---|---|---|---|
| **ci** | GitHub Actions | lint, types, unit tests, image builds | hermetic: moto, no credentials |
| **dev** | docker-compose on a laptop | build and debug DAGs | own S3 prefix + zero-copy clone `DEV_IO_GROVER_RAW` (0018) |
| **staging** | MWAA staging environment (or the compose stack in CI) | release gate | staging bucket/prefix + `STAGING_GROVER_RAW` or a per-PR clone |
| **production** | MWAA production environment | real loads | prod bucket + `GROVER_RAW` |

Environment-specific values come from one variable, `ENV`, plus per-environment Terraform var files
(`infra/terraform/envs/<env>.tfvars`) and Airflow connections — the DAG code is identical everywhere.

## Promotion flow (trunk-based)
One long-lived branch, `main`; short-lived `feature/*` branches.

1. **PR → `main`** — required CI checks (lint, types, unit tests, image builds) + review.
2. **Merge to `main` → automatic deploy to staging**, then the staging gate:
   - DAGs imported in the exact runtime image (`apache/airflow:3.3.1-python3.12` + constraints) — catches
     version and shared-code breakage;
   - integration tests and a generator → DAG end-to-end run against staging S3/Snowflake;
   - data-quality checks pass.
3. **Promote to production** — the same commit, after a manual approval on the GitHub `production`
   Environment (DAGs/requirements synced to the MWAA S3 bucket; Terraform applied with `envs/prod.tfvars`).
   A failing gate blocks promotion; `main` is fixed forward or reverted.

## Options considered
- **GitFlow-style `develop` → `main`** — maps a branch to staging, but adds a second long-lived branch,
  merge-back overhead and drift between branches. Rejected: trunk-based is simpler to reason about, and the
  same safety comes from the staging gate + approval step.

## Scope in this repository
Implemented: **ci** and **dev**. Staging/production are described here and in the README; Terraform and config
are parameterised by `ENV` so adding them is configuration, not code.
