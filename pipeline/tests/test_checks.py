from __future__ import annotations

from ingestion.checks import (
    CopySummary,
    DayStats,
    ListedFile,
    Status,
    evaluate,
    landing_key,
    parse_list_rows,
    summarize_copy,
)

KB = 1024


def _eval(listed, loaded, stats, copy=None, max_rate=0.05):
    return evaluate(
        listed=listed,
        loaded_keys=loaded,
        stats=stats,
        copy=copy or CopySummary(),
        max_malformed_rate=max_rate,
        min_file_bytes=2 * KB,
        max_file_bytes=16 * KB,
    )


def _stats(rows=100, malformed=0, files=2, dups=0, late=0) -> DayStats:
    return DayStats(rows, malformed, files, dups, late)


FILES = [ListedFile("dt=2026-12-06/a.json", 4 * KB), ListedFile("dt=2026-12-06/b", 8 * KB)]
KEYS = {f.key for f in FILES}


def test_landing_key_matches_list_and_metadata_names() -> None:
    assert landing_key("s3://bkt/events/dt=2026-12-06/x.log") == "dt=2026-12-06/x.log"
    assert landing_key("dt=2026-12-06/x.log") == "dt=2026-12-06/x.log"


def test_parse_list_rows() -> None:
    rows = [{"name": "s3://b/events/dt=2026-12-06/f", "size": 2048, "md5": "x"}]
    assert parse_list_rows(rows) == [ListedFile("dt=2026-12-06/f", 2048)]


def test_summarize_copy_per_file_rows() -> None:
    rows = [
        {"file": "a", "status": "LOADED", "rows_loaded": 10, "errors_seen": 0, "first_error": None},
        {
            "file": "b",
            "status": "PARTIALLY_LOADED",
            "rows_loaded": 4,
            "errors_seen": 1,
            "first_error": "bad",
        },
    ]
    s = summarize_copy(rows)
    assert (s.files_loaded, s.files_partially_loaded, s.rows_loaded, s.errors_seen) == (1, 1, 14, 1)
    assert s.first_errors == ["b: bad"]


def test_summarize_copy_nothing_new() -> None:
    assert summarize_copy([{"status": "Copy executed with 0 files processed."}]) == CopySummary()


def test_clean_day_passes() -> None:
    assert _eval(FILES, KEYS, _stats()).status is Status.PASSED


def test_rerun_with_everything_already_loaded_passes() -> None:
    # COPY loaded 0 new files, but all listed files are in the table -> fine (idempotent rerun).
    assert _eval(FILES, KEYS, _stats(), CopySummary(files_loaded=0)).status is Status.PASSED


def test_missing_file_fails() -> None:
    result = _eval(FILES, {"dt=2026-12-06/a.json"}, _stats())
    assert result.status is Status.FAILED
    assert any("not in the raw table" in m for m in result.messages)


def test_copy_errors_fail() -> None:
    result = _eval(FILES, KEYS, _stats(), CopySummary(files_failed=1, first_errors=["b: x"]))
    assert result.status is Status.FAILED


def test_few_malformed_lines_warn() -> None:
    result = _eval(FILES, KEYS, _stats(rows=100, malformed=1))
    assert result.status is Status.WARNING


def test_many_malformed_lines_fail() -> None:
    assert _eval(FILES, KEYS, _stats(rows=100, malformed=6)).status is Status.FAILED


def test_files_but_no_rows_fail() -> None:
    assert _eval(FILES, KEYS, _stats(rows=0)).status is Status.FAILED


def test_odd_file_sizes_warn() -> None:
    files = [*FILES, ListedFile("dt=2026-12-06/huge", 20 * KB)]
    result = _eval(files, {f.key for f in files}, _stats())
    assert result.status is Status.WARNING


def test_duplicates_and_late_events_are_informational() -> None:
    result = _eval(FILES, KEYS, _stats(dups=3, late=2))
    assert result.status is Status.PASSED
    assert len(result.messages) == 2
