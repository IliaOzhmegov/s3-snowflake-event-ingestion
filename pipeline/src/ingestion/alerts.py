"""Notifications: Slack incoming webhook when configured, always the task log.

One message per run, at the level the checks decided (checks.Notify), so a bad day produces one
notification, not one per file or per retry. Sending never fails the load: a broken webhook is
logged and the pipeline carries on.
"""

from __future__ import annotations

import json
import logging
import urllib.request
from typing import Any

from ingestion.checks import Notify

log = logging.getLogger(__name__)

_PREFIX = {
    Notify.WARNING: ":warning: WARNING",
    Notify.ALERT: ":rotating_light: ALERT",
    Notify.CRITICAL: ":fire: CRITICAL",
}


def format_message(level: Notify, title: str, lines: list[str]) -> str:
    return "\n".join(
        [f"{_PREFIX.get(level, level.value)} {title}", *(f"• {line}" for line in lines)]
    )


def notify(level: Notify, title: str, lines: list[str], webhook_url: str = "") -> None:
    if level is Notify.NONE:
        return
    text = format_message(level, title, lines)
    log.warning("notification:\n%s", text)
    if not webhook_url:
        return
    try:
        request = urllib.request.Request(
            webhook_url,
            data=json.dumps({"text": text}).encode(),
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(request, timeout=10) as response:
            response.read()
    except Exception:  # a failing webhook must never fail the load
        log.exception("could not send the Slack notification")


def task_failure_lines(context: dict[str, Any]) -> list[str]:
    """What an engineer needs first: which task, which day, why, and where to look."""
    ti = context.get("task_instance")
    params = context.get("params") or {}
    return [
        f"task: {getattr(ti, 'task_id', '?')} (try {getattr(ti, 'try_number', '?')})",
        f"run: {context.get('run_id')} landing_date param: {params.get('landing_date')}",
        f"error: {context.get('exception')}",
        f"log: {getattr(ti, 'log_url', 'see the Airflow UI')}",
    ]
