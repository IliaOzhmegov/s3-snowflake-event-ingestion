from __future__ import annotations

import os
import tempfile
from pathlib import Path

# Isolated Airflow home for DAG parsing tests (no metadata DB needed for parsing).
os.environ.setdefault("AIRFLOW_HOME", tempfile.mkdtemp(prefix="airflow-test-"))
os.environ.setdefault("AIRFLOW__CORE__LOAD_EXAMPLES", "False")
os.environ.setdefault("AIRFLOW__CORE__UNIT_TEST_MODE", "True")

PIPELINE_DIR = Path(__file__).resolve().parents[1]
DAGS_DIR = PIPELINE_DIR / "dags"
