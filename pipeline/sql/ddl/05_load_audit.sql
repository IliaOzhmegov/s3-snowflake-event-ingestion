-- One row per check run: what was listed, loaded and found, and the verdict.
-- CREATE OR ALTER keeps existing rows and adds new columns to an existing table. Snowflake can only
-- add columns at the END of the list: append new columns after the last one, never in between.
CREATE OR ALTER TABLE LOAD_AUDIT (
    PIPELINE VARCHAR NOT NULL,
    LANDING_DATE DATE NOT NULL,
    AIRFLOW_RUN_ID VARCHAR,
    FILES_LISTED NUMBER,
    FILES_LOADED_THIS_RUN NUMBER,
    FILES_IN_TABLE NUMBER,
    FILES_OUT_OF_SIZE_BOUNDS NUMBER,
    ROWS_TOTAL NUMBER,
    ROWS_MALFORMED NUMBER,
    DUPLICATE_EVENTS NUMBER,
    LATE_EVENTS NUMBER,
    STATUS VARCHAR NOT NULL COMMENT 'PASSED / WARNING / FAILED / NO_DATA',
    MESSAGES VARCHAR,
    MISSING_FILES ARRAY COMMENT 'Listed files not in the raw table, with the COPY error if any',
    CHECKED_AT TIMESTAMP_LTZ NOT NULL DEFAULT CURRENT_TIMESTAMP(),
    FAILED_FILES NUMBER COMMENT 'Number of listed files not in the raw table',
    FAILED_FILE_RATE FLOAT COMMENT 'FAILED_FILES / FILES_LISTED',
    UNRESOLVED_FAILED_FILES NUMBER COMMENT 'Files still failed on other landing days',
    OLDEST_UNRESOLVED_FAILURE_AT TIMESTAMP_LTZ COMMENT 'First failure of the oldest of them',
    NOTIFY_LEVEL VARCHAR COMMENT 'NONE / WARNING / ALERT / CRITICAL',
    FAILED_BYTES NUMBER COMMENT 'Bytes of the listed files not in the raw table',
    FAILED_BYTE_RATE FLOAT COMMENT 'FAILED_BYTES / bytes listed',
    IS_COMPLETE BOOLEAN COMMENT 'Every listed file loaded and checks not failed',
    COPY_QUERY_ID VARCHAR COMMENT 'Snowflake query id of the COPY INTO (see COPY_HISTORY)'
)
COMMENT = 'Per-run load checks of the ingestion DAGs. Managed by the events_copy_into DAG.';
