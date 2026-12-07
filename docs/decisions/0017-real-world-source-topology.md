# 0017 — Real-world source topology: the events come from separate systems

- **Status:** Accepted (documents the assumption gap; not implemented in this assessment)
- **Date:** 2026-12-07

## Context
The brief describes a single S3 feed where every event type arrives mixed in the same files, and we
implement exactly that (`GROVER_RAW.OPERATIONAL_EVENTS`, ADR 0016). **That is a simplification.** In a real
rental business, the lifecycle events are produced by different systems — internal services, a payment
provider, logistics carriers, a warehouse, an ERP — each with its own format, delivery mechanism, latency,
reliability and owner. A raw layer that pretends they are one source hides exactly the differences data
consumers need to understand (freshness, completeness, who to ask when it breaks).

## Where each event would really come from

| Lifecycle step (our `event_type`) | Real system of record | Typical delivery to the warehouse | Raw landing |
|---|---|---|---|
| `order_placed`, order cancelled, subscription changes | Internal order / subscription service (Grover's platform) | Transactional outbox or CDC (e.g. Debezium) → Kafka → S3 sink or Snowflake Kafka connector | `GROVER_RAW.ORDER_SERVICE` |
| `payment_processed` (initial, monthly), refunds, chargebacks | Payment service provider (Stripe / Adyen) | Webhooks + API, via a managed connector (Fivetran / Airbyte) | `GROVER_RAW.STRIPE` (or `ADYEN`) |
| Internal view of payments (dunning, retries) | Internal billing service | Outbox → Kafka → S3 | `GROVER_RAW.BILLING_SERVICE` |
| `order_shipped`, delivery / tracking updates | Carriers / 3PL (DHL, UPS, DPD, Hermes) | Tracking webhooks, API polling, or daily CSV over SFTP → S3 | `GROVER_RAW.DHL`, `GROVER_RAW.UPS`, … (or one schema per 3PL aggregator) |
| `return_completed`, device inspection / condition | Warehouse management system | Database replication or file exports | `GROVER_RAW.WMS` |
| `buyout_completed`, invoices, revenue | ERP (e.g. SAP) | Batch extracts / replication | `GROVER_RAW.SAP` |
| Customer master data, support cases | CRM (e.g. Salesforce) | Managed connector | `GROVER_RAW.SALESFORCE` |

Note the overlap: "payment succeeded" exists in **both** the internal billing service and the PSP. They are
different facts (what the platform believes vs. what the provider settled) and both are kept; reconciling them
is a valuable dbt model in itself.

## How it would be organised

```
GROVER_RAW                      one schema per source system, as delivered, append-only
  ├── ORDER_SERVICE  ├── BILLING_SERVICE  ├── STRIPE  ├── DHL  ├── WMS  ├── SAP  ├── SALESFORCE
GROVER_STAGING (dbt)            one staging model per source table: typed, renamed, deduplicated
  stg_order_service__orders, stg_stripe__charges, stg_dhl__shipment_events, …
GROVER_ANALYTICS (dbt)          integrated across sources on order_id / customer_id / device_id
  fct_rental_lifecycle, fct_payments (reconciled platform vs PSP), dim_customers, dim_devices, …
```

Per source, documented once and enforced in code:
- **Owner** (producing team / vendor) and an escalation contact.
- **Ingestion mechanism** and **freshness SLA** (Kafka: minutes; PSP connector: ~15 min; carrier SFTP: daily).
- **Contract**: schema, versioning, PII classification (payments and CRM need masking policies).
- **dbt source freshness** tests per source, so a late carrier file doesn't look like "no shipments today".

S3-delivered sources share one landing convention:
`s3://<landing-bucket>/<source>/<feed>/dt=YYYY-MM-DD/<file>`, e.g. `dhl/tracking/dt=…`, `order_service/events/dt=…`.

## How this assessment's pipeline generalises
Nothing in the design is specific to one feed:
- The DAG is driven by a small per-feed config (S3 prefix, file format, target schema/table, schedule). In
  production this becomes a **DAG factory**: one config entry per S3 feed → one DAG per feed, same tested code.
- Each feed gets its own stage, file format, raw table and load-errors table in its own schema — the layout of
  `OPERATIONAL_EVENTS` is the template.
- Managed-connector sources (Stripe, Salesforce) don't go through this DAG at all; they land in their own
  schemas via the connector, and Airflow only orchestrates downstream dbt runs.

## Why we didn't build it here
Simulating several sources means several formats, feeds, tables and DAG configs — roughly 1–2 hours more on
a 3–4 hour assessment, without demonstrating anything new about incremental, idempotent loading. The brief's
single feed is implemented faithfully; this record states how it would look in reality.
