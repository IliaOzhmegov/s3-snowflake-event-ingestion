# Event model — device-rental subscription lifecycle

Synthetic operational events produced by `generator/`, modelled on a consumer-electronics rental subscription
(rent a phone/laptop/console monthly, then return or buy it out). Rationale: [ADR 0014](decisions/0014-event-model-rental-lifecycle.md).

## Lifecycle

```
order_placed ──▶ payment_processed ──▶ order_shipped ──▶ payment_processed ──▶ return_completed
                 (initial)                               (monthly, repeats;     │
                                                          may fail)             └─▶ buyout_completed
```

Business rules (used by data-quality checks):
- An order is shipped only after its **initial** payment succeeded.
- Monthly payments happen only after shipment; a `failed` payment may be retried (another event, same order).
- An order ends **once**: either `return_completed` or `buyout_completed`, never both.
- Not every order reaches the end within the generated window — most are mid-subscription.
- Orders placed **before** the window appear only through their later events (monthly payments, returns,
  buyouts); their `order_placed` is outside the data, so checks only apply rules to orders seen from the start.

## Assessment vs reality

In this assessment every event type arrives through **one** feed (`GROVER_RAW.OPERATIONAL_EVENTS`), as the brief
describes. In reality they come from different systems:

| `event_type` | Real-world source |
|---|---|
| `order_placed` | internal order / subscription service |
| `payment_processed` | payment provider (Stripe/Adyen) + internal billing service |
| `order_shipped` | carriers / 3PL (DHL, UPS, …) |
| `return_completed` | warehouse management system |
| `buyout_completed` | ERP (SAP) / billing |

How that would be organised (one raw schema per source, reconciliation in dbt):
[ADR 0017](decisions/0017-real-world-source-topology.md).

## Envelope (every event)

| Field | Type | Notes |
|---|---|---|
| `event_id` | UUID string | unique per event; dedupe key downstream (dbt staging, ADR 0016) |
| `event_type` | string | one of the types below |
| `event_ts` | ISO-8601 UTC string | when it happened (may be before the file's `dt` → late event) |
| `schema_version` | int | starts at `1` |
| `order_id` | string | `ord_<hex>` |
| `customer_id` | string | `cus_<hex>` |
| `data` | object | type-specific fields below |

## Event types (`data` fields)

| `event_type` | `data` fields |
|---|---|
| `order_placed` | `device_id`, `product_sku`, `category` (smartphone, laptop, tablet, console, wearable, camera), `rental_months` (1, 3, 6, 12, 18, 24), `monthly_price` (decimal EUR), `country` (DE, AT, NL, ES, US) |
| `payment_processed` | `payment_id`, `payment_type` (`initial` \| `monthly`), `status` (`succeeded` \| `failed`), `amount`, `currency`, `method` (card, paypal, sepa), `failure_reason` (only when failed) |
| `order_shipped` | `shipment_id`, `carrier`, `warehouse`, `tracking_number` |
| `return_completed` | `device_id`, `condition` (`like_new` \| `good` \| `damaged`), `months_rented` |
| `buyout_completed` | `device_id`, `buyout_price`, `currency`, `months_rented` |

## File format

NDJSON — one event per line, mixed types per file, 2–16 KB per file
(see [ADR 0002](decisions/0002-file-format-ndjson.md) and [ADR 0003](decisions/0003-s3-layout-and-naming.md)).

```json
{"event_id":"7c1e…","event_type":"order_placed","event_ts":"2026-12-03T09:14:07Z","schema_version":1,"order_id":"ord_9f2a…","customer_id":"cus_41bd…","data":{"device_id":"dev_…","product_sku":"SKU-IPH15-128","category":"smartphone","rental_months":12,"monthly_price":"39.90","country":"DE"}}
```

The generator also injects a small, configurable share of **edge cases**: malformed lines, duplicate events,
and late events (whose `event_ts` falls on the previous day).
