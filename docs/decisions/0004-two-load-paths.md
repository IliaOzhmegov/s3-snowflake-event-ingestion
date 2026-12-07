# 0004 — Two load paths: Airflow COPY INTO and Snowpipe

- **Status:** Accepted — path 1 (`events_copy_into`) **implemented and verified**; path 2 (Snowpipe) **designed, not implemented yet**
- **Date:** 2026-12-07

## Context
The legacy pipeline full-scans S3 and overwrites the table. We need an incremental, production-grade path
that reviewers can also run end-to-end with minimal setup.

## Options considered
1. **Airflow-driven `COPY INTO` from an external stage**, scoped to the run's day prefix — deterministic,
   backfillable, all control in Airflow, minimal cloud wiring.
2. **Snowpipe auto-ingest** (S3 event → SQS → pipe) — near-real-time, serverless, priced per-file which
   suits many small files; needs SQS notification + IAM wiring; Airflow becomes monitor/transform layer.
3. **Python (boto3 + connector) row inserts** — rejected: slow, reinvents load metadata.

## Decision
Design both, build `events_copy_into` first (default, demo path), then Snowpipe (production path). Both land in the
raw layer (0005, 0016) and share the same load checks; modelling happens downstream in dbt.

## Consequences
- More surface area — mitigated by shared SQL for transform/checks.
- Separate raw tables per path (0005) to avoid double loading.
- Snowpipe needs Terraform-managed infra (0008).
