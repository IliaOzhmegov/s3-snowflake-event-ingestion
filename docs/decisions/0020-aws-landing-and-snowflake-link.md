# 0020 — AWS landing bucket and the S3 ↔ Snowflake link

- **Status:** Accepted
- **Date:** 2026-12-07

## Context
Snowflake must read the event files from S3 without long-lived AWS keys, with the narrowest possible access, and
the setup must be reproducible. The storage integration and the IAM role reference each other: the role's trust
policy needs the IAM user Snowflake generates for the integration, and the integration needs the role's ARN.

## Decisions

### Three Terraform stacks, applied in order
| Stack | Owns | Depends on |
|---|---|---|
| `infra/terraform/aws` | S3 landing bucket | — |
| `infra/terraform/snowflake` | database, schema, warehouse, roles, users | — |
| `infra/terraform/s3_integration` | IAM role for Snowflake + storage integration + `USAGE` grants (later: S3 → Snowpipe notification) | outputs of both (`terraform_remote_state`) |

The cross-cloud link lives in its own stack so neither base stack needs the other cloud's provider, and the
circular reference resolves in **one apply**: we set our own `STORAGE_AWS_EXTERNAL_ID` (random UUID) and the role
ARN is computed from its name, so Snowflake creates the integration first, and the IAM role's trust policy is
then built from the integration's generated IAM user ARN.

### Bucket hardening
Block all public access; ACLs disabled (`BucketOwnerEnforced`); SSE-S3 encryption with bucket keys; versioning
(protects against accidental overwrite/delete) with noncurrent versions expiring after 30 days; TLS-only bucket
policy; incomplete multipart uploads aborted after 7 days. Name `<env>-grover-operational-events-<account id>`,
e.g. `prod-grover-operational-events-554904372026` — environment first, like the Snowflake prefix, so names
sort and filter by environment: the environment is explicit wherever the name shows up (logs,
Snowflake stage URLs, IAM policies, support tickets) even though each environment has its own account, and the
account id makes it globally unique without a random suffix. (Snowflake objects drop the prefix in production;
S3 names keep `prod-` explicit because they are global and copied into many other systems.)

### Least privilege for Snowflake
The IAM role can only `GetObject`/`ListBucket` under `events/` — no write, no delete (we never use `PURGE`).
The integration's `STORAGE_ALLOWED_LOCATIONS` is limited to the same prefix, so even a Snowflake admin can't point
a stage elsewhere through it. Trust requires the external ID (confused-deputy protection).

### No ACCOUNTADMIN in automation
`CREATE INTEGRATION` is delegated to `SYSADMIN` once, in the bootstrap SQL run by a human ACCOUNTADMIN; Terraform
keeps running as `TERRAFORM_SVC` with `SYSADMIN`/`SECURITYADMIN` (0019). We first tried granting it from Terraform
as `SECURITYADMIN`, but `MANAGE GRANTS` is not sufficient for this global privilege
(`003102 Grant not executed: Insufficient privileges`) — granting it would require ACCOUNTADMIN in automation,
which is exactly what we avoid. So it stays a documented one-time manual step.

### Humans use IAM Identity Center, not root
Terraform authenticates with an SSO profile (`aws sso login`, short-lived credentials). Root is only used once,
to enable Identity Center and create an admin user.

## Consequences
- Airflow needs **no AWS credentials**: it reaches S3 only through Snowflake (stage + integration), e.g. checking
  whether a day's prefix has files with `LIST @stage/dt=…`. One secret fewer to manage.
- **One AWS account per environment**, inside an AWS Organization whose management account runs no workloads:
  `prod-data-platform` hosts the demo stack that feeds `GROVER_RAW`; `dev-data-platform` is reserved for a dev
  bucket (`envs/dev.tfvars`) when developers need their own landing zone. Each account gets its own SSO profile
  (`grover-prod`, `grover-dev`), so a command can never hit the wrong environment by accident.
