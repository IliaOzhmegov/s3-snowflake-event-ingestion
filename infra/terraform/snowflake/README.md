# Snowflake — account-level objects and access

`envs/prod.tfvars` deploys the production-shaped raw database (ADR 0016, 0018):

| Object | Name |
|---|---|
| Database (permanent, 7-day Time Travel) | `GROVER_RAW` |
| Schema (managed access) | `GROVER_RAW.OPERATIONAL_EVENTS` |
| Warehouse (XSMALL, auto-suspend 60 s) | `GROVER_INGEST_WH` |
| Roles (→ SYSADMIN) | `GROVER_RAW_LOADER` (Airflow), `GROVER_RAW_READER` (dbt/analysts) |
| Service user (key pair, no password) | `GROVER_AIRFLOW_SVC` |
| Developer role (→ SYSADMIN, → you) | `GROVER_RAW_DEVELOPER` — owns developer clones such as `DEV_IO_GROVER_RAW` |

Not managed here: tables, file format, stage, pipe (pipeline SQL, ADR 0008) and the developer clone
(`task sf:clone`, ADR 0018).

## Deploy from a laptop

Terraform authenticates as the key-pair service user `TERRAFORM_SVC` (ADR 0019).
In `.env`: `SNOWFLAKE_ORGANIZATION_NAME`, `SNOWFLAKE_ACCOUNT_NAME`, `SNOWFLAKE_ADMIN_USER` (your login).

```bash
task sf:bootstrap-sql        # once: prints SQL -> run it as ACCOUNTADMIN in a Snowsight worksheet
task sf:plan                 # review
task sf:apply                # applies exactly the reviewed plan
task sf:clone PREFIX=DEV_IO  # DEV_IO_GROVER_RAW = zero-copy clone of GROVER_RAW (rerun to refresh)
```

Snowsight = Snowflake's web UI (https://app.snowflake.com). New worksheet: **+** (top left) → **SQL Worksheet**.

Teardown: `DROP DATABASE DEV_IO_GROVER_RAW;` then
`terraform -chdir=infra/terraform/snowflake destroy -var-file=envs/prod.tfvars`.
