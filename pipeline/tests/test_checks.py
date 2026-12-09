from __future__ import annotations

from ingestion.checks import (
    CopySummary,
    DayStats,
    ListedFile,
    Notify,
    Status,
    evaluate,
    find_late_files,
    landing_key,
    parse_list_rows,
    summarize_copy,
)

KB = 1024


def _eval(listed, loaded, stats, copy=None, max_rate=0.05, max_failed_file_rate=0.01):
    return evaluate(
        listed=listed,
        loaded_keys=loaded,
        stats=stats,
        copy=copy or CopySummary(),
        max_failed_file_rate=max_failed_file_rate,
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


def test_summarize_copy_captures_skipped_files_with_errors() -> None:
    rows = [
        {"file": "dt=2026-12-06/a", "status": "LOADED", "rows_loaded": 10, "errors_seen": 0},
        {
            "file": "s3://b/events/dt=2026-12-06/b",
            "status": "LOAD_FAILED",
            "rows_loaded": 0,
            "errors_seen": 1,
            "first_error": "Invalid UTF8 detected in string",
            "first_error_line": 3,
        },
    ]
    s = summarize_copy(rows)
    assert (s.files_loaded, s.files_failed, s.rows_loaded, s.errors_seen) == (1, 1, 10, 1)
    assert s.failed_files == [
        {"file": "dt=2026-12-06/b", "error": "Invalid UTF8 detected in string", "line": 3}
    ]


def test_summarize_copy_nothing_new() -> None:
    assert summarize_copy([{"status": "Copy executed with 0 files processed."}]) == CopySummary()


def test_clean_day_passes() -> None:
    assert _eval(FILES, KEYS, _stats()).status is Status.PASSED


def test_rerun_with_everything_already_loaded_passes() -> None:
    # COPY loaded 0 new files, but all listed files are in the table -> fine (idempotent rerun).
    assert _eval(FILES, KEYS, _stats(), CopySummary(files_loaded=0)).status is Status.PASSED


def _day(n: int) -> list[ListedFile]:
    return [ListedFile(f"dt=2026-12-06/f{i:03}", 4 * KB) for i in range(n)]


def test_no_failed_files_passes_quietly() -> None:
    result = _eval(FILES, KEYS, _stats())
    assert (result.status, result.notify, result.complete) == (Status.PASSED, Notify.NONE, True)


def test_failed_files_within_threshold_warn_and_notify_but_day_is_incomplete() -> None:
    files = _day(200)
    loaded = {f.key for f in files[1:]}  # 1 of 200 = 0.5% <= 1%
    copy = CopySummary(failed_files=[{"file": files[0].key, "error": "Invalid UTF8", "line": 3}])
    result = _eval(files, loaded, _stats(files=199), copy)
    assert (result.status, result.notify) == (Status.WARNING, Notify.WARNING)
    assert result.complete is False  # run succeeds, downstream is not triggered
    assert result.missing_files == [{"file": files[0].key, "error": "Invalid UTF8"}]
    assert (result.failed_file_count, result.failed_file_rate) == (1, 0.005)


def test_failed_files_above_threshold_fail_and_alert() -> None:
    result = _eval(FILES, {"dt=2026-12-06/a.json"}, _stats(files=1))  # 1 of 2 = 50%
    assert (result.status, result.notify, result.complete) == (Status.FAILED, Notify.ALERT, False)
    assert result.missing_files == [{"file": "dt=2026-12-06/b", "error": None}]


def test_threshold_is_configurable() -> None:
    result = _eval(FILES, {"dt=2026-12-06/a.json"}, _stats(files=1), max_failed_file_rate=0.5)
    assert result.status is Status.WARNING


def test_all_files_failed_is_critical() -> None:
    result = _eval(FILES, set(), _stats(rows=0, files=0))
    assert (result.status, result.notify) == (Status.FAILED, Notify.CRITICAL)
    assert any("systemic" in m for m in result.messages)


def test_skipped_corrupt_file_is_reported_with_its_copy_error() -> None:
    copy = CopySummary(
        files_loaded=1,
        files_failed=1,
        failed_files=[{"file": "dt=2026-12-06/b", "error": "Invalid UTF8", "line": 3}],
    )
    result = _eval(FILES, {"dt=2026-12-06/a.json"}, _stats(files=1), copy)
    assert result.missing_files == [{"file": "dt=2026-12-06/b", "error": "Invalid UTF8"}]
    assert any("dt=2026-12-06/b (Invalid UTF8)" in m for m in result.messages)


def test_rerun_after_remediation_completes_the_day() -> None:
    # The fixed file is loaded by the rerun (COPY retries LOAD_FAILED files): nothing is missing.
    result = _eval(FILES, KEYS, _stats(), CopySummary(files_loaded=1))
    assert (result.status, result.complete, result.missing_files) == (Status.PASSED, True, [])


def test_partially_loaded_file_is_critical() -> None:
    # Impossible with ON_ERROR = SKIP_FILE; rows would be silently missing, so it is critical.
    result = _eval(FILES, KEYS, _stats(), CopySummary(files_partially_loaded=1))
    assert (result.status, result.notify) == (Status.FAILED, Notify.CRITICAL)


def test_failed_outranks_warning_and_malformed_rows_need_no_notification() -> None:
    files = _day(200)
    result = _eval(files, {f.key for f in files[1:]}, _stats(rows=100, malformed=50))
    assert (result.status, result.notify) == (Status.FAILED, Notify.ALERT)
    assert _eval(FILES, KEYS, _stats(rows=100, malformed=1)).notify is Notify.NONE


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


def test_empty_day_is_no_data_not_failed_and_not_complete() -> None:
    result = _eval([], set(), _stats(rows=0, files=0))
    assert (result.status, result.notify, result.complete) == (Status.NO_DATA, Notify.NONE, False)


def test_failed_rate_exactly_at_threshold_is_tolerated() -> None:
    files = _day(100)  # 1 of 100 = exactly 1 %
    result = _eval(files, {f.key for f in files[1:]}, _stats(files=99))
    assert (result.failed_file_rate, result.status, result.notify) == (
        0.01,
        Status.WARNING,
        Notify.WARNING,
    )


def test_failed_bytes_are_measured_against_the_whole_day() -> None:
    files = [ListedFile("dt=2026-12-06/small", 2 * KB), ListedFile("dt=2026-12-06/big", 6 * KB)]
    result = _eval(files, {"dt=2026-12-06/small"}, _stats(files=1), max_failed_file_rate=0.5)
    assert (result.failed_bytes, result.failed_byte_rate) == (6 * KB, 0.75)


def test_folder_placeholders_are_not_files() -> None:
    rows = [
        {"name": "s3://b/events/dt=2026-12-06/", "size": 0},
        {"name": "s3://b/events/dt=2026-12-06/f", "size": 2048},
    ]
    assert parse_list_rows(rows) == [ListedFile("dt=2026-12-06/f", 2048)]


def test_late_files_exclude_loaded_and_known_failures() -> None:
    listed = {"dt=2026-12-06/a", "dt=2026-12-06/broken", "dt=2026-12-06/late"}
    loaded = {"dt=2026-12-06/a"}
    known = {"dt=2026-12-06/broken"}
    assert find_late_files(listed, loaded, known) == ["dt=2026-12-06/late"]
    assert find_late_files(listed, listed, set()) == []
