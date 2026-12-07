# 0006 — Raw layer: VARIANT + file lineage columns

- **Status:** Accepted
- **Date:** 2026-12-07

## Decision
Raw tables store the event as-is plus load metadata:
`payload VARIANT, _file_name (METADATA$FILENAME), _file_row_number (METADATA$FILE_ROW_NUMBER),
_file_last_modified (METADATA$FILE_LAST_MODIFIED), _loaded_at TIMESTAMP_LTZ DEFAULT CURRENT_TIMESTAMP()`.

## Why
- **Schema drift tolerance**: new/renamed fields never break the load; typing happens downstream.
- **Lineage & debugging**: any downstream row traces back to an exact S3 object and line.
- **Replay**: every downstream model can be rebuilt from raw without re-reading S3.

## Consequences
Typed extraction lives in one place downstream: the dbt staging model (0016).
