# 0011 — Python 3.12 and Airflow 3.3.1: dictated by Amazon MWAA

> **TL;DR** — Production Airflow at Grover runs on AWS, i.e. Amazon MWAA. MWAA's newest runtime is
> **Airflow 3.3.1 on Python 3.12**, and MWAA offers **no Python 3.13/3.14** runtime. We pin exactly that, so
> what we develop and test is what production runs. Newer Python/Airflow are a deliberate *non*-choice.

- **Status:** Accepted
- **Date:** 2026-12-07

## Context
Grover runs on AWS; the managed Airflow there is Amazon MWAA. MWAA fixes the Python version per Airflow
version, and lags upstream Airflow releases. As of this date
([MWAA supported versions](https://docs.aws.amazon.com/mwaa/latest/userguide/airflow-versions.html)):

| MWAA Airflow version | Python |
|---|---|
| 3.3.1 (newest, available since 2026-09-01) | 3.12 |
| 3.2.1 | 3.12 |
| 3.0.6 | 3.12 |
| 2.11.x | 3.12 |
| ≤ 2.10.x | 3.11 |

**MWAA offers no Python 3.13 or 3.14 runtime.** Upstream Airflow 3.4.0 supports 3.11–3.14 (not 3.15), but
3.4.0 itself is not available on MWAA.

## Options considered
1. **Latest everything (Python 3.14, Airflow 3.4.0)** — works locally, but DAGs could rely on features or
   behaviour that don't exist on MWAA; first deployment becomes a migration. 3.14 also still shows
   ecosystem friction (snowflake-connector warns about an incompatible pyarrow on 3.14).
2. **Match MWAA's newest runtime (Python 3.12, Airflow 3.3.1)** — what we test is what production runs.

## Decision
Option 2.
- Python **3.12** for the whole workspace (one interpreter for both members keeps tooling simple; the
  generator has no reason to differ).
- `apache-airflow==3.3.1` and providers pinned to the versions in Airflow's official
  `constraints-3.3.1/constraints-3.12.txt` (the same file MWAA installs against).
- Shared runtime libraries (`boto3`, `botocore`, `snowflake-connector-python`) constrained to the same file
  via `[tool.uv] constraint-dependencies`.
- Docker image `apache/airflow:3.3.1-python3.12`; extra packages installed with the constraints file.

## Consequences
- DAGs move to MWAA unchanged; local tests reflect production.
- Upgrades are a deliberate, single change (Airflow + providers + constraints + image tag), validated by the
  staging gate (0013) — never a drive-by bump of one package.
- Revisit when MWAA publishes a newer Airflow/Python pair.
