from __future__ import annotations

import pytest
from airflow.dag_processing.dagbag import DagBag

from .conftest import DAGS_DIR


@pytest.fixture(scope="module")
def dagbag() -> DagBag:
    return DagBag(dag_folder=str(DAGS_DIR))


def test_dags_import_without_errors(dagbag: DagBag) -> None:
    assert dagbag.import_errors == {}
    assert "events_copy_into" in dagbag.dags


def test_task_graph(dagbag: DagBag) -> None:
    dag = dagbag.dags["events_copy_into"]
    assert set(dag.task_ids) == {
        "resolve_date",
        "ensure_objects",
        "list_landing_files",
        "copy_into",
        "check_and_audit",
    }
    up = {t.task_id: set(t.upstream_task_ids) for t in dag.tasks}
    assert up["ensure_objects"] == {"resolve_date"}
    assert up["list_landing_files"] == {"resolve_date", "ensure_objects"}
    assert up["copy_into"] == {"resolve_date", "list_landing_files"}
    assert up["check_and_audit"] == {"resolve_date", "list_landing_files", "copy_into"}


def test_scheduling_is_incremental_and_safe(dagbag: DagBag) -> None:
    dag = dagbag.dags["events_copy_into"]
    assert dag.catchup is True
    assert dag.max_active_runs == 3
    assert "landing_date" in dag.params
    assert all(t.retries == 2 for t in dag.tasks)
