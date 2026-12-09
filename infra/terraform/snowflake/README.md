# Snowflake — account-level objects and access

`envs/prod.tfvars` deploys the production-shaped raw database (ADR 0016):

| Object | Name |
|---|---|
| Database (permanent, 7-day Time Travel) | `GROVER_RAW` |
| Schema (managed access) | `GROVER_RAW.OPERATIONAL_EVENTS` |
| Warehouse (XSMALL, auto-suspend 60 s) | `GROVER_INGEST_WH` |
| Roles (→ SYSADMIN) | `GROVER_RAW_LOADER` (Airflow), `GROVER_RAW_READER` (dbt/analysts) |
| Service user (key pair, no password) | `GROVER_AIRFLOW_SVC` |
| Developer role (→ SYSADMIN, → you) | `GROVER_RAW_DEVELOPER` — reads `GROVER_RAW` (via the reader role); would own developer clones (ADR 0018, designed) |

Not managed here: tables, file format, stage, pipe (pipeline SQL, ADR 0008).

## Deploy from a laptop

Terraform authenticates as the key-pair service user `TERRAFORM_SVC` (ADR 0019).
In `.env`: `SNOWFLAKE_ORGANIZATION_NAME`, `SNOWFLAKE_ACCOUNT_NAME`, `SNOWFLAKE_ADMIN_USER` (your login).

```bash
task sf:bootstrap-sql        # once: prints SQL -> run it as ACCOUNTADMIN in a Snowsight worksheet
task sf:plan                 # review
task sf:apply                # applies exactly the reviewed plan
```

Snowsight = Snowflake's web UI (https://app.snowflake.com). New worksheet: **+** (top left) → **SQL Worksheet**.

Teardown: `task sf:destroy` (see the main README, *Clean up*).
