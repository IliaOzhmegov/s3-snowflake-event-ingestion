-- Failures left over from other landing days (this day is judged by its own checks).
SELECT
    COUNT(*) AS UNRESOLVED_FAILED_FILES,
    MIN(FIRST_FAILED_AT) AS OLDEST_UNRESOLVED_FAILURE_AT
FROM UNRESOLVED_LOAD_FAILURES
WHERE
    PIPELINE = '{{ pipeline }}'
    AND LANDING_DATE != '{{ landing_date }}'::DATE;
