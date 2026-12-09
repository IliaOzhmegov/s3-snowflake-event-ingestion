# 0007 — Incremental, idempotent loading and edge cases

- **Status:** Accepted
- **Date:** 2026-12-07

## Context
Legacy: full bucket scan + target overwrite → cost grows with history, data disappears during overwrite,
reruns are unsafe, no visibility into bad records.

## Decision
- Daily DAG, `catchup=True`, each run scoped to the landing prefix `dt={{ ds }}` (see 0003).
- `COPY INTO` relies on Snowflake load metadata (64-day, file-level) — reruns skip already-loaded files.
- Raw is append-only with file lineage; event-level dedup on `event_id` happens in dbt staging (0016).

## Edge cases handled
| Case | Handling |
|---|---|
| No files for the day / prefix missing | `LIST` on the day's prefix returns nothing → run skipped, not failed |
| Malformed JSON lines | every line stored raw, `TRY_PARSE_JSON` → `PAYLOAD` NULL; view `LIFECYCLE_EVENTS_LOAD_ERRORS`; fail if rate > threshold (0021) |
| Duplicate files | Snowflake load metadata — a file is loaded once per table |
| Duplicate events (at-least-once producers) | kept in raw (it's what the source sent), counted by a check; dbt staging dedups on `event_id` |
| Late-arriving events | land in the current `dt` prefix (0003) — loaded normally; counted by a DQ check (`event_ts` date ≠ `dt`) |
| Files uploaded into an *old* prefix | picked up by the lookback (0022) or `task dag:reprocess -- <day>` — idempotent, loads only the new files |
| Reruns / backfills | logical-date templating; everything idempotent |
| Schema drift | VARIANT raw — new/changed fields never break the load; typing happens in dbt |
| Files outside 2–16 KB | check flags them (warning) |
| Load metadata > 64 days | `FORCE` never used; dbt dedup on `event_id` remains the final guard |
| Timezones | UTC everywhere |
