# 0005 — Separate raw table per load path

- **Status:** Accepted (revised: the shared `CORE.EVENTS` table moved out of the pipeline into dbt, see 0016)
- **Date:** 2026-12-07

## Context
Bulk `COPY INTO` and Snowpipe keep **independent** load metadata. If both target one table, the same file can
be loaded twice.

## Decision
- `OPERATIONAL_EVENTS.LIFECYCLE_EVENTS_COPY` ← `COPY INTO` path.
- `OPERATIONAL_EVENTS.LIFECYCLE_EVENTS_PIPE` ← Snowpipe path (designed, not implemented yet).
- Downstream (dbt) reads whichever path is active for an environment and deduplicates on `event_id` (0016).

## Consequences
- Each path is independently safe to retry; running both can never double-load a table.
- Clear lineage per path; switching mechanisms doesn't change the source schema.
