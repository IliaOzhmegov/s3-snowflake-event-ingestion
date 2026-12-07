# 0002 — Source file format: NDJSON

- **Status:** Accepted
- **Date:** 2026-12-07

## Context
The brief leaves file format to us. Files are tiny (2–16 KB), numerous (hundreds/day), and event schemas
vary by event type and evolve over time.

## Options considered
1. **CSV** — compact, but rigid schema, quoting pitfalls, no nesting.
2. **Parquet/Avro** — typed and efficient at scale, but per-file overhead dominates 2–16 KB files, and they
   are not human-inspectable.
3. **NDJSON (one JSON event per line)** — self-describing, supports nesting and heterogeneous event types,
   loads natively into Snowflake `VARIANT`, a bad line doesn't poison the whole file.

## Decision
NDJSON, uncompressed, mixed event types per file (e.g. `order_placed`, `payment_captured`,
`rental_started`, `device_returned`). Every event carries `event_id` (UUID), `event_type`,
`event_ts` (UTC ISO-8601) and `schema_version`.

## Consequences
- Schema-on-read: raw layer stores `VARIANT`; typing happens downstream in dbt (0006, 0016).
- Per-line error isolation: a broken line never affects its neighbours; it is kept raw and flagged (0021).
- Uncompressed keeps the 2–16 KB size requirement literal and observable; at scale we'd gzip.
