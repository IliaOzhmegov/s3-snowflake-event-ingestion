# Architecture

```
                 ┌──────────────────────┐
 docker run ───▶ │  event-generator     │  tens of 2–16 KB NDJSON files / day, last 3 days
                 └──────────┬───────────┘
                            ▼
        s3://<bucket>/events/dt=YYYY-MM-DD/<random-name>        (dt = landing day, UTC)
                 │                                   │
   (path 1) Airflow: events_copy_into     (path 2) S3 event ─▶ SQS ─▶ Snowpipe
     sensor(dt) → ensure DDL →                       │
     COPY INTO (dt prefix) →                         │
     capture rejects → load checks                   │   Airflow: events_snowpipe
                 │                                   │   (COPY_HISTORY(dt) → load checks)
                 ▼                                   ▼
  ┌───────────── <PREFIX>_GROVER_RAW.OPERATIONAL_EVENTS ─────────────┐
  │  LIFECYCLE_EVENTS_COPY      LIFECYCLE_EVENTS_PIPE             │  append-only, VARIANT + file lineage
  │  LIFECYCLE_EVENTS_LOAD_ERRORS                                 │
  └───────────────────────────────┬───────────────────────────────┘
                                  ▼   (out of scope: dbt)
                stg_operational_events__lifecycle_events  → marts      dedup on event_id, typing, business rules
```

The ingestion pipeline owns everything up to the raw layer; modelling is dbt's job
([ADR 0016](decisions/0016-snowflake-naming-and-layout.md)).
