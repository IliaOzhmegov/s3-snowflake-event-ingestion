-- Incremental by construction: only the run's landing-day prefix is read, and Snowflake's
-- load metadata skips files this table already loaded (safe retries/reruns, no full scan,
-- no overwrite).
-- File-level atomicity: a file Snowflake cannot read (e.g. invalid UTF-8) is skipped whole and
-- marked LOAD_FAILED, so the next COPY retries it; the day's other files still load. Malformed
-- JSON is not an error here: TRY_PARSE_JSON keeps such lines with PAYLOAD = NULL (ADR 0021).
COPY INTO LIFECYCLE_EVENTS_COPY (
    RAW_LINE,
    PAYLOAD,
    _LANDING_DATE,
    _FILE_NAME,
    _FILE_ROW_NUMBER,
    _FILE_LAST_MODIFIED,
    _FILE_CONTENT_KEY,
    _AIRFLOW_RUN_ID
)
FROM (
    SELECT
        $1 AS RAW_LINE,
        TRY_PARSE_JSON($1) AS PAYLOAD,
        '{{ landing_date }}'::DATE AS LANDING_DATE,
        METADATA$FILENAME AS FILE_NAME,
        METADATA$FILE_ROW_NUMBER AS FILE_ROW_NUMBER,
        METADATA$FILE_LAST_MODIFIED AS FILE_LAST_MODIFIED,
        METADATA$FILE_CONTENT_KEY AS FILE_CONTENT_KEY,
        '{{ run_id }}' AS AIRFLOW_RUN_ID
    FROM @EVENTS_STAGE/dt={{ landing_date }}/
)
FILE_FORMAT = (FORMAT_NAME = 'NDJSON_LINES')
ON_ERROR = SKIP_FILE;
