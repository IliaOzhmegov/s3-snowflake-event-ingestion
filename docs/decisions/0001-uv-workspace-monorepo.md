# 0001 — Monorepo as a uv workspace

- **Status:** Accepted
- **Date:** 2026-12-07

## Context
The brief asks for two containerized components (generator, Airflow pipeline) in a single GitHub repo with
clean structure and linting/tests. The generator image must be small and public; the pipeline needs Airflow
and its providers (a very large dependency tree).

## Options considered
1. **Single Python package** — simplest, but the generator image would drag Airflow's dependencies or need
   ad-hoc extras.
2. **Two separate repos** — clean isolation, but the brief wants one repo link, and shared tooling would be
   duplicated.
3. **One repo, uv workspace with two members** — one lockfile, one tooling config, independent dependency sets.

## Decision
Option 3. Root `pyproject.toml` declares the workspace (`generator`, `pipeline`) and holds shared dev tooling
(ruff, sqlfluff, pytest, mypy, pre-commit). Each member has its own `pyproject.toml`; the generator
has its own Dockerfile, the pipeline runs unmodified in the official Airflow image (0009).

## Consequences
- Generator image installs only `event-generator` (`uv sync --package event-generator`).
- A single `uv.lock` guarantees CI, pre-commit and local runs use identical tool versions.
- All members resolve to one compatible set — Airflow's pins constrain the generator's libs (acceptable;
  generator deps are tiny).
