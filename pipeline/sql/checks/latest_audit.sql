-- Latest audit row per landing day in a range: which earlier days were already checked, and which
-- of their files are known failures (the lookback for late files skips those).
SELECT
    LANDING_DATE,
    MISSING_FILES
FROM LOAD_AUDIT
WHERE
    PIPELINE = '{{ pipeline }}'
    AND LANDING_DATE BETWEEN '{{ from_date }}'::DATE AND '{{ landing_date }}'::DATE - 1
QUALIFY ROW_NUMBER() OVER (PARTITION BY LANDING_DATE ORDER BY CHECKED_AT DESC) = 1;
