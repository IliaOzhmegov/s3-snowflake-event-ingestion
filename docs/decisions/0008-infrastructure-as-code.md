# 0008 — Infrastructure as code: Terraform for cloud wiring, SQL for tables

- **Status:** Accepted
- **Date:** 2026-12-07

## Context
Snowflake ↔ S3 access requires a storage integration and an IAM role whose trust policy references the
integration's generated IAM user/external ID — a two-sided dance that's error-prone by hand. Snowpipe
also needs an S3 → SQS event notification pointing to the pipe's queue.

## Decision
Split by **who owns the object and how often it changes**:

| Layer | Tool | Objects |
|---|---|---|
| Account level + access (platform team, rarely changes) | **Terraform** | `infra/terraform/snowflake`: warehouse, database, schema, roles, grants, Airflow service user, storage integration. `infra/terraform/aws`: S3 bucket, IAM role for Snowflake, S3 → Snowpipe SQS notification |
| Schema objects (pipeline code, changes with the DAGs) | **Idempotent SQL** in `pipeline/sql/ddl` (`CREATE ... IF NOT EXISTS`), run by the DAG's first task as the loader role | file format, stage, raw tables, load-errors table, pipe |

- Terraform uses the system roles Snowflake recommends: `SYSADMIN` for objects, `SECURITYADMIN` for roles,
  users and grants (two provider aliases), not `ACCOUNTADMIN`. Auth: key-pair service user `TERRAFORM_SVC` (0019).
- Local state for manual deploys from a laptop; shared environments use a remote S3 backend with locking.

## Why the split
- The Snowflake provider (2.24) still marks file format, stage, pipe, table and storage-integration resources
  as **preview** (opt-in, may break without a major version). Account/security objects are stable (GA).
- Table and pipe definitions are coupled to the COPY statements in the DAG — reviewing them in the same PR,
  versioned with the code that uses them, avoids drift between "what Terraform created" and "what the DAG expects".
- The loader role owns what it creates, so the DAG can evolve its schema objects without platform tickets.

## Consequences
- The storage integration (`snowflake_storage_integration_aws`) is account-level and security-sensitive, so it
  belongs to Terraform; in provider 2.24 this resource is already stable (no preview opt-in needed).
- Reviewers need Terraform for the account-level setup; the README also lists the equivalent SQL.
