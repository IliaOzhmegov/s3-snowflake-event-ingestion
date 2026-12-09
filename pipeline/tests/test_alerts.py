from __future__ import annotations

import json
from typing import Any

import pytest

from ingestion import alerts
from ingestion.checks import Notify


class _Response:
    def __enter__(self) -> _Response:
        return self

    def __exit__(self, *args: object) -> None:
        return None

    def read(self) -> bytes:
        return b"ok"


def test_none_sends_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(alerts.urllib.request, "urlopen", pytest.fail)
    alerts.notify(Notify.NONE, "t", ["x"], "https://hooks.slack.test/x")


def test_without_webhook_only_logs(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(alerts.urllib.request, "urlopen", pytest.fail)
    alerts.notify(Notify.ALERT, "t", ["x"])


def test_posts_one_slack_message(monkeypatch: pytest.MonkeyPatch) -> None:
    sent: list[Any] = []
    monkeypatch.setattr(
        alerts.urllib.request, "urlopen", lambda req, timeout: sent.append(req) or _Response()
    )
    alerts.notify(Notify.CRITICAL, "dt=2026-12-06: FAILED", ["every file failed"], "https://h/x")
    assert len(sent) == 1
    text = json.loads(sent[0].data)["text"]
    assert text.startswith(":fire: CRITICAL dt=2026-12-06: FAILED")
    assert "• every file failed" in text


def test_broken_webhook_never_fails_the_load(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*args: object, **kwargs: object) -> None:
        raise OSError("slack is down")

    monkeypatch.setattr(alerts.urllib.request, "urlopen", boom)
    alerts.notify(Notify.ALERT, "t", ["x"], "https://h/x")  # must not raise


def test_task_failure_lines() -> None:
    class TI:
        task_id, try_number, log_url = "copy_into", 3, "http://localhost:8080/log"

    lines = alerts.task_failure_lines(
        {"task_instance": TI(), "run_id": "r1", "params": {}, "exception": ValueError("boom")}
    )
    assert lines[0] == "task: copy_into (try 3)"
    assert "error: boom" in lines
