# S3 ↔ Snowflake link

IAM role `grover-snowflake-s3-read` (read-only on `s3://<bucket>/events/`) + Snowflake storage integration
`GROVER_RAW_S3_INTEGRATION`, with `USAGE` for `GROVER_RAW_LOADER` and `GROVER_RAW_DEVELOPER`. Why one separate
stack and how the circular trust resolves in one apply: ADR 0020.

Prerequisites: `task aws:apply`, `task sf:apply`, and the bootstrap grant
`GRANT CREATE INTEGRATION ON ACCOUNT TO ROLE SYSADMIN;` (in `../snowflake/bootstrap.sql`, run as ACCOUNTADMIN).

```bash
task link:plan
task link:apply
```

Check from Snowflake (Snowsight, role SYSADMIN):

```sql
DESC INTEGRATION GROVER_RAW_S3_INTEGRATION;   -- STORAGE_AWS_ROLE_ARN, STORAGE_ALLOWED_LOCATIONS
```
