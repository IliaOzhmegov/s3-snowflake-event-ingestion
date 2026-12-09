from __future__ import annotations

import importlib.util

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
        "publish_complete_day",
        "find_late_days",
        "reprocess_late_days",
    }
    up = {t.task_id: set(t.upstream_task_ids) for t in dag.tasks}
    assert up["ensure_objects"] == {"resolve_date"}
    assert up["list_landing_files"] == {"resolve_date", "ensure_objects"}
    assert up["copy_into"] == {"resolve_date", "list_landing_files"}
    assert up["check_and_audit"] == {"resolve_date", "list_landing_files", "copy_into"}
    assert up["publish_complete_day"] == {"resolve_date", "check_and_audit"}
    assert up["find_late_days"] == {"resolve_date", "ensure_objects"}
    assert up["reprocess_late_days"] == {"find_late_days"}


def test_late_days_are_reprocessed_by_this_dag(dagbag: DagBag) -> None:
    trigger = dagbag.dags["events_copy_into"].get_task("reprocess_late_days")
    assert trigger.partial_kwargs["trigger_dag_id"] == "events_copy_into"


def test_scheduling_is_incremental_and_safe(dagbag: DagBag) -> None:
    dag = dagbag.dags["events_copy_into"]
    assert dag.catchup is True
    assert dag.max_active_runs == 1
    assert "landing_date" in dag.params
    assert all(t.retries == 2 for t in dag.tasks)
    assert all(t.execution_timeout.total_seconds() == 600 for t in dag.tasks)


def test_downstream_is_gated_on_a_complete_day(dagbag: DagBag) -> None:
    # Only publish_complete_day emits the asset, and it is skipped unless the day is complete.
    check = dagbag.dags["events_copy_into"].get_task("publish_complete_day")
    asset = "grover_raw.operational_events.lifecycle_events_copy"
    assert [a.name for a in check.outlets] == [asset]
    assert all(not t.outlets for t in dagbag.dags["events_copy_into"].tasks if t is not check)


def test_every_task_alerts_on_final_failure(dagbag: DagBag) -> None:
    for t in dagbag.dags["events_copy_into"].tasks:
        assert t.on_failure_callback, t.task_id


def test_failure_callback_stays_quiet_when_checks_already_notified(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    spec = importlib.util.spec_from_file_location(
        "events_copy_into_dag", DAGS_DIR / "events_copy_into.py"
    )
    assert spec
    assert spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    sent: list[object] = []
    monkeypatch.setattr(module, "notify", lambda *a, **k: sent.append(a))
    module._on_task_failure({"exception": module.ChecksFailed("checks failed")})
    assert sent == []
    module._on_task_failure({"exception": RuntimeError("warehouse unavailable"), "run_id": "r"})
    assert len(sent) == 1
