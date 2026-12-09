# 0015 — Mock data generator design

- **Status:** Accepted
- **Date:** 2026-12-07

## Context
Reviewers must be able to `docker run` a public image and get realistic source data in *their* S3:
tens of 2–16 KB files per day for the last 3 days, one distinguishable location per day, unpredictable names.

## Decisions
| Topic | Decision | Why |
|---|---|---|
| Size guarantee | Files are filled line by line up to a random target in [2 KB, 16 KB − 1 KB]; lines are < 1 KB; leftovers go into files with room | 2–16 KB holds **by construction**, not by luck; asserted for every file and in tests |
| Days | Last `DAYS` (3) **complete** UTC days, ending yesterday; `END_DATE` overrides | a complete day is what a daily DAG run processes; no events "from the future" |
| Data realism | Lifecycle stories (ADR 0014); orders placed before the window contribute monthly payments, returns, buyouts | coherent ids and business rules for DQ checks |
| Edge cases | Configurable rates: malformed (truncated) lines 1%, duplicate deliveries 2%, late events 3% | exercises the pipeline's error handling with realistic producer failures |
| Determinism | Optional `SEED` drives every random choice, including names | reproducible tests; reruns with a seed overwrite the same keys (idempotent) |
| Dependencies | stdlib + boto3 only (no Faker) | small image, full control over line size, deterministic output |
| Config | Every flag has an env var; `.env` works with `--env-file` | zero-friction `docker run` |
| Failure UX | Bucket check before writing; exit code 1 with a hint on S3/credential errors, 2 on bad args | reviewers see *why* it failed, nothing half-written on bad credentials |
| Image | uv multi-stage build from the workspace lockfile, `python:3.12-slim`, non-root uid 10001, **multi-arch (amd64 + arm64)** | same pinned deps as tests; works on Intel CI hosts and Apple Silicon laptops |
| Publishing | `task gen:push`: one multi-arch (amd64 + arm64) build pushed to Docker Hub, tagged `latest` and the package version; CI builds the image on every push | one command, same build every time; a tag-triggered release workflow is the production next step |

## Consequences
- File count per day is a *target* drawn from the range; leftovers rarely add one extra file.
- Without `SEED`, each run adds new files (new event ids) — like a producer emitting more data.
