# 0010 — Testing and quality strategy

- **Status:** Accepted
- **Date:** 2026-12-07

## Decision
| Layer | Tool | What |
|---|---|---|
| Lint/format | ruff, sqlfluff (snowflake), hadolint, terraform fmt/validate | style + common bugs |
| Types | mypy (`src/` only) | helper/generator correctness |
| Unit | pytest + moto | generator: size ∈ [2 KB,16 KB], unpredictable names, 3 day prefixes, valid NDJSON, S3 writes; pipeline: DagBag imports cleanly, expected tasks/deps, SQL renders |
| Integration (local) | `task test:integration`: pytest `-m integration` against real S3 + Snowflake, temporary tables, own test files | corrupt file skipped whole, malformed line kept, re-delivery loads alone, audit `MERGE` one row per run, read queries compile |
| E2E (manual) | the README's steps 9–11 against real S3 + Snowflake | first load, idempotent rerun, late file, empty day; results in `LOAD_AUDIT` (0021, 0022) |
| CI | GitHub Actions calling the same `task` targets as local dev (0012) | lint + types + unit tests + docker builds on every push/PR (the image is published with `task gen:push`) |
| Staging | DAG import in the MWAA-equivalent image + integration tests against staging DB (0013) | catches version/shared-code breakage before production |

## Why
Unit tests stay hermetic and fast (no cloud credentials in CI); real-cloud behaviour is covered by the local
integration tests and the documented, repeatable E2E run. Running both in CI against a per-PR zero-copy clone
(0018) is the next step (listed under known limitations).
