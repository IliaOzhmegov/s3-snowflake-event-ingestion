-- Raw layer: every delivered line, append-only, with file lineage (ADR 0006, 0016, 0021).
CREATE TABLE IF NOT EXISTS LIFECYCLE_EVENTS_COPY (
    RAW_LINE VARCHAR NOT NULL COMMENT 'Line exactly as delivered',
    PAYLOAD VARIANT COMMENT 'TRY_PARSE_JSON(RAW_LINE), NULL means the line is not valid JSON',
    _LANDING_DATE DATE NOT NULL COMMENT 'dt= prefix the file was loaded from (UTC landing day)',
    _FILE_NAME VARCHAR NOT NULL COMMENT 'Path of the source file relative to the stage',
    _FILE_ROW_NUMBER NUMBER NOT NULL COMMENT 'Line number within the source file',
    _FILE_LAST_MODIFIED TIMESTAMP_NTZ COMMENT 'S3 last-modified time of the source file',
    _FILE_CONTENT_KEY VARCHAR COMMENT 'Checksum of the source file',
    _AIRFLOW_RUN_ID VARCHAR COMMENT 'Airflow run that loaded the row',
    _LOADED_AT TIMESTAMP_LTZ NOT NULL DEFAULT CURRENT_TIMESTAMP() COMMENT 'Load time'
)
COMMENT = 'Raw lifecycle events loaded by Airflow COPY INTO. Append-only, dedup/typing in dbt.';
