# 0016 — Snowflake naming, layout and where the pipeline stops

- **Status:** Accepted
- **Date:** 2026-12-07

## Context
We need a home for the ingested data that scales to many sources (SAP, Salesforce, Stripe, …), keeps personal
dev environments from colliding, and keeps business logic out of ingestion.

## Decisions

### 1. The pipeline stops at the raw layer; anything business-shaped belongs to dbt
The ingestion pipeline delivers **source data as delivered**: append-only, with file lineage, nothing removed.
Deduplication by `event_id`, typing, and business rules (lifecycle checks) are modelling concerns and live
in dbt (`stg_operational_events__lifecycle_events` and onwards), owned by analytics engineers / data champions.
The pipeline still guarantees what is *technically* its job: every file loaded exactly once, malformed records
captured, loads observable and safe to rerun (0007).

### 2. One database per layer, one schema per source system
```
<PREFIX>_GROVER_RAW                      database: raw layer only
  ├── OPERATIONAL_EVENTS                 schema: the feed described in the brief
  │     ├── LIFECYCLE_EVENTS_COPY        raw table, loaded by Airflow COPY INTO
  │     ├── LIFECYCLE_EVENTS_PIPE        raw table for Snowpipe (designed, not built yet)
  │     ├── LIFECYCLE_EVENTS_LOAD_ERRORS view: malformed lines with file + line no.
  │     └── stage, file format, pipe     load objects next to the tables they feed
  └── STRIPE / DHL / SAP / SALESFORCE …  other sources, same pattern (see 0017)
```
**Why `OPERATIONAL_EVENTS`:** the brief delivers all event types through one feed (one bucket, mixed files, one
envelope), and calls it "operational events". The raw layer mirrors how data *arrives*, so one feed = one schema;
splitting it by domain while loading would put routing/business logic into ingestion. Splitting by domain
happens in dbt staging. In reality these events come from **different systems** — how that would be organised
is documented in [0017](0017-real-world-source-topology.md).

Schemas are named after the **source**, not the **ingestion mechanism** (`KAFKA`, `FIVETRAN`, `S3`):
the mechanism changes over time (Kafka → S3 → Snowpipe) while consumers keep referring to the same source.
The mechanism is visible in table/object names and metadata, not in what dbt sources point at.

### 3. Environment prefix
All account-level objects carry one prefix: none in production, `STAGING` for staging, and
`<ENV>_<OWNER>` (e.g. `DEV_IO`) for personal developer clones (0018).

| Env | Database | Warehouse | Roles | Airflow user |
|---|---|---|---|---|
| production | `GROVER_RAW` | `GROVER_INGEST_WH` | `GROVER_RAW_LOADER` / `_READER` | `GROVER_AIRFLOW_SVC` |
| staging | `STAGING_GROVER_RAW` | `STAGING_GROVER_INGEST_WH` | `STAGING_GROVER_RAW_LOADER` / `_READER` | `STAGING_GROVER_AIRFLOW_SVC` |
| developer (clone) | `DEV_IO_GROVER_RAW` | shares `GROVER_INGEST_WH` | `GROVER_RAW_DEVELOPER` (owner) | — |

For this assessment we deploy **`GROVER_RAW`** (production-shaped; the local Airflow writes here for the demo);
personal developer databases such as `DEV_IO_GROVER_RAW` are zero-copy clones of it, designed in 0018.
Database/schema/table names are fixed by this convention; only the prefix varies.

### 4. Access model
- `*_RAW_LOADER` — Airflow: create/load tables, file formats, stages, pipes in the source schema; uses the
  ingest warehouse.
- `*_RAW_READER` — dbt/analysts: `SELECT` on current and future tables/views.
- Both roll up to `SYSADMIN`. Schemas use **managed access** (grants controlled centrally, not by object owners).
- Airflow authenticates as a `TYPE = SERVICE` user with **key-pair auth** (no password; MFA-safe).
- Production is permanent with 7-day Time Travel; developer clones get 1-day Time Travel (disposable).

## Consequences
- dbt sources: `source('operational_events', 'lifecycle_events_copy')` — stable regardless of load mechanism.
- Duplicates are visible in raw by design; the dbt staging model dedups on `event_id` with
  `QUALIFY ROW_NUMBER() OVER (PARTITION BY event_id ORDER BY _loaded_at) = 1`.
- Supersedes the `CORE.EVENTS` part of 0004/0005.
