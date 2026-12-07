# 0014 — Synthetic event model: device-rental subscription lifecycle

- **Status:** Accepted
- **Date:** 2026-12-07

## Context
Random, unrelated events would load fine but can't be reasoned about or queried meaningfully. Grover's
business is renting consumer electronics on a subscription, so a lifecycle around that makes the data
believable for analysts and lets data-quality checks express business rules.

## Decision
A simple ordered lifecycle per order (not a full state machine):
`order_placed → payment_processed (initial) → order_shipped → payment_processed (monthly, may fail)
→ return_completed | buyout_completed`.
Events share `order_id`, `customer_id`, `device_id`; full contract in [docs/events.md](../events.md).

## Consequences
- Enables meaningful checks (e.g. no shipment without an initial payment in history).
- Kept deliberately small to stay within the assessment's time budget.
