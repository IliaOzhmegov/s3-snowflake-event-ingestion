# 0010 — Testing and quality strategy

- **Status:** Accepted
- **Date:** 2026-12-07

## Decision
| Layer | Tool | What |
|---|---|---|
| Lint/format | ruff, sqlfluff (snowflake), hadolint, terraform fmt/validate | style + common bugs |
| Types | mypy (`src/` only) | helper/generator correctness |
| Unit | pytest + moto | generator: size ∈ [2 KB,16 KB], unpredictable names, 3 day prefixes, valid NDJSON, S3 writes; pipeline: DagBag imports cleanly, expected tasks/deps, SQL renders |
| E2E (manual) | `task dag:test` against real S3 + Snowflake | first load + idempotent rerun verified, results in `LOAD_AUDIT` (0021) |
| Integration (not built) | would be pytest `-m integration` against a per-PR zero-copy clone (0018) | gap: currently covered only by the manual E2E run |
| CI | GitHub Actions calling the same `task` targets as local dev (0012) | lint + types + unit tests + docker builds on every push/PR (the image is published with `task gen:push`) |
| Staging | DAG import in the MWAA-equivalent image + integration tests against staging DB (0013) | catches version/shared-code breakage before production |

## Why
Unit tests stay hermetic and fast (no cloud credentials in CI); real-cloud behaviour is covered by the
documented, repeatable E2E run. Automated integration tests are the next step (listed under known limitations).
