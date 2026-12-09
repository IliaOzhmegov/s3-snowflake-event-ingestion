# Architecture

```mermaid
flowchart LR
    gen["event-generator<br/>docker run · last 3 days"] -->|"tens of 2–16 KB NDJSON files / day"| s3[("S3<br/>events/dt=YYYY-MM-DD/&lt;random name&gt;<br/>dt = landing day, UTC")]

    subgraph p1["Path 1 · built · Airflow events_copy_into"]
        direction TB
        a1["ensure DDL"] --> a2["LIST dt= · NO_DATA if empty"]
        a2 --> a3["COPY INTO · SKIP_FILE · raw lines"]
        a3 --> a4["checks + LOAD_AUDIT<br/>asset event if complete"]
        a5["lookback: late files → late__&lt;day&gt; runs"]
    end

    subgraph p2["Path 2 · designed, not built"]
        direction TB
        b1["S3 event → SQS → Snowpipe"] --> b2["Airflow events_snowpipe<br/>COPY_HISTORY(dt) → load checks"]
    end

    subgraph raw["&lt;PREFIX&gt;_GROVER_RAW.OPERATIONAL_EVENTS · append-only: raw line + VARIANT + lineage"]
        direction TB
        r1[("LIFECYCLE_EVENTS_COPY")]
        r2[("LIFECYCLE_EVENTS_PIPE<br/>(designed)")]
        r3["LIFECYCLE_EVENTS_LOAD_ERRORS (view)<br/>LOAD_AUDIT · UNRESOLVED_LOAD_FAILURES (view)"]
    end

    s3 --> p1
    s3 -.-> p2
    p1 --> raw
    p2 -.-> raw
    raw -.->|"out of scope"| dbt["dbt<br/>stg_operational_events__lifecycle_events → marts<br/>dedup on event_id, typing, business rules"]
```

The ingestion pipeline owns everything up to the raw layer; modelling is dbt's job
([ADR 0016](decisions/0016-snowflake-naming-and-layout.md)).
