from __future__ import annotations

import json
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta

import pytest

from event_generator.config import MAX_FILE_BYTES, MIN_FILE_BYTES, GeneratorConfig
from event_generator.generator import GeneratedFile, generate, summarize

from .conftest import END

ENVELOPE = {
    "event_id",
    "event_type",
    "event_ts",
    "schema_version",
    "order_id",
    "customer_id",
    "data",
}


def _events(files: list[GeneratedFile]) -> list[tuple[GeneratedFile, dict]]:
    out = []
    for f in files:
        for line in f.body.decode().splitlines():
            try:
                out.append((f, json.loads(line)))
            except json.JSONDecodeError:
                continue
    return out


def _ts(event: dict) -> datetime:
    return datetime.fromisoformat(event["event_ts"].replace("Z", "+00:00"))


@pytest.mark.parametrize(
    "cfg",
    [
        GeneratorConfig(end_date=END, seed=1),
        GeneratorConfig(end_date=END, seed=2, files_per_day_min=1, files_per_day_max=1),
        GeneratorConfig(end_date=END, seed=3, files_per_day_min=90, files_per_day_max=90),
        GeneratorConfig(
            end_date=END, seed=4, malformed_rate=0.3, duplicate_rate=0.3, late_rate=0.3
        ),
        GeneratorConfig(end_date=END, seed=5, days=7),
    ],
)
def test_every_file_is_between_2_and_16_kb(cfg: GeneratorConfig) -> None:
    sizes = [f.size for f in generate(cfg)]
    assert sizes
    assert all(MIN_FILE_BYTES <= s <= MAX_FILE_BYTES for s in sizes), (min(sizes), max(sizes))


def test_one_distinct_prefix_per_day(default_files: list[GeneratedFile]) -> None:
    prefixes = {f.key.rsplit("/", 1)[0] for f in default_files}
    assert prefixes == {
        "events/dt=2026-12-01",
        "events/dt=2026-12-02",
        "events/dt=2026-12-03",
    }


def test_tens_of_files_per_day(default_files: list[GeneratedFile]) -> None:
    for stats in summarize(default_files):
        # target is 20-60; leftovers can rarely add an extra file
        assert 20 <= stats.files <= 62, stats


def test_keys_are_unique(default_files: list[GeneratedFile]) -> None:
    keys = [f.key for f in default_files]
    assert len(keys) == len(set(keys))


def test_lines_are_newline_terminated_ndjson(clean_files: list[GeneratedFile]) -> None:
    for f in clean_files:
        text = f.body.decode()
        assert text.endswith("\n")
        for line in text.splitlines():
            event = json.loads(line)
            assert set(event) == ENVELOPE
            assert event["schema_version"] == 1


def test_clean_run_events_land_on_their_own_day(clean_files: list[GeneratedFile]) -> None:
    for f, event in _events(clean_files):
        assert _ts(event).date() == f.day


def test_late_events_land_exactly_one_day_later(default_files: list[GeneratedFile]) -> None:
    lags = Counter((f.day - _ts(e).date()).days for f, e in _events(default_files))
    assert set(lags) <= {0, 1}
    assert lags[1] > 0, "default config should produce some late events"


def test_no_events_after_window(default_files: list[GeneratedFile]) -> None:
    assert all(_ts(e).date() <= END for _, e in _events(default_files))


def test_default_config_injects_malformed_and_duplicates(default_files) -> None:
    total = sum(f.line_count for f in default_files)
    valid = _events(default_files)
    malformed = total - len(valid)
    dup_ids = sum(c - 1 for c in Counter(e["event_id"] for _, e in valid).values() if c > 1)
    assert 0 < malformed < total * 0.05
    assert 0 < dup_ids < total * 0.06


def test_clean_run_has_unique_event_ids(clean_files: list[GeneratedFile]) -> None:
    ids = [e["event_id"] for _, e in _events(clean_files)]
    assert len(ids) == len(set(ids))


def test_lifecycle_rules_hold(clean_files: list[GeneratedFile]) -> None:
    by_order: dict[str, list[dict]] = defaultdict(list)
    for _, e in _events(clean_files):
        by_order[e["order_id"]].append(e)

    for order_id, events in by_order.items():
        events.sort(key=_ts)
        types = [e["event_type"] for e in events]
        assert not ("return_completed" in types and "buyout_completed" in types), order_id
        if "order_placed" not in types:
            continue  # order placed before the window
        assert types[0] == "order_placed"
        payments = [e for e in events if e["event_type"] == "payment_processed"]
        assert all(p["data"]["payment_type"] == "initial" for p in payments)
        if "order_shipped" in types:
            shipped = _ts(events[types.index("order_shipped")])
            assert any(p["data"]["status"] == "succeeded" and _ts(p) < shipped for p in payments), (
                order_id
            )


def test_failed_payments_carry_reason(default_files: list[GeneratedFile]) -> None:
    for _, e in _events(default_files):
        if e["event_type"] == "payment_processed":
            assert ("failure_reason" in e["data"]) == (e["data"]["status"] == "failed")


def test_same_seed_is_deterministic() -> None:
    cfg = GeneratorConfig(end_date=END, seed=99)
    a, b = generate(cfg), generate(cfg)
    assert [(f.key, f.body) for f in a] == [(f.key, f.body) for f in b]


def test_different_seeds_differ() -> None:
    a = generate(GeneratorConfig(end_date=END, seed=1, days=1))
    b = generate(GeneratorConfig(end_date=END, seed=2, days=1))
    assert {f.key for f in a}.isdisjoint({f.key for f in b})


def test_default_end_date_is_yesterday() -> None:
    from event_generator.config import default_end_date

    cfg = GeneratorConfig(days=3)
    assert cfg.day_list[-1] == default_end_date()
    assert cfg.day_list[0] == default_end_date() - timedelta(days=2)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"days": 0},
        {"files_per_day_min": 0},
        {"files_per_day_min": 10, "files_per_day_max": 5},
        {"late_rate": 1.0},
        {"malformed_rate": -0.1},
        {"prefix": "/events"},
    ],
)
def test_invalid_config_rejected(kwargs: dict) -> None:
    with pytest.raises(ValueError, match=r"\w"):
        GeneratorConfig(end_date=date(2026, 1, 1), **kwargs)
