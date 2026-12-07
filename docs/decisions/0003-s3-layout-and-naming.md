# 0003 — S3 layout and file naming

- **Status:** Accepted
- **Date:** 2026-12-07

## Context
Each of the last 3 days must be distinguishable in the bucket, while file names must be
"unconventional and not predictable". The legacy pipeline scanned the whole bucket on every run.

## Options considered
1. **Date in the file name** — contradicts "unpredictable names"; still forces listing the whole bucket.
2. **`dt=` prefix by event date** — requires re-opening old partitions whenever a late event arrives.
3. **`dt=` prefix by landing (arrival) date** — the usual landing-zone convention.

## Decision
`s3://<bucket>/<prefix>/dt=YYYY-MM-DD/<random-token>[.<ext>]`

- `dt` = **UTC date the file landed** (option 3), not the date of the events inside it.
- Token is random (hex/uuid fragments, varying length); extension varies (`.json`, `.ndjson`, `.log`, none).
- The pipeline **never parses file names**; it relies on prefix + Snowflake load metadata.

## Consequences
- Each daily run reads exactly one prefix → incremental by construction, no bucket scans.
- Late events simply land in a later prefix; old partitions are never revisited (simplifies 0007).
- A file may contain events whose `event_ts` date ≠ `dt` (late events); the generator produces a few on
  purpose, and the pipeline reports them as a data-quality metric rather than rejecting them.
