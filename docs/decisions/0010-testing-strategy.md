# 0010 — Testing and quality strategy

- **Status:** Accepted
- **Date:** 2026-12-07

## Decision
| Layer | Tool | What |
|---|---|---|
| Lint/format | ruff, sqlfluff (snowflake), hadolint, terraform fmt/validate | style + common bugs |
| Types | mypy (`src/` only) | helper/generator correctness |
| Unit | pytest + moto | generator: size ∈ [2 KB,16 KB], unpredictable names, 3 day prefixes, valid NDJSON, S3 writes; pipeline: DagBag imports cleanly, expected tasks/deps, SQL renders |
| Integration | pytest `-m integration` | real S3 + Snowflake, run manually with `.env` |
| E2E | README walkthrough | generator image → compose → trigger DAG → verify counts |
| CI | GitHub Actions calling the same `task` targets as local dev (0012) | lint + types + unit tests + docker builds on every push/PR; publish image on tag |
| Staging | DAG import in the MWAA-equivalent image + integration tests against staging DB (0013) | catches version/shared-code breakage before production |

## Why
Unit tests stay hermetic and fast (no cloud credentials in CI); real-cloud behaviour is covered by
integration tests and the documented E2E run.
