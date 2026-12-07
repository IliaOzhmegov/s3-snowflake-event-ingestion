-- Lines that are not valid JSON: kept in raw (nothing is dropped), surfaced here for triage.
CREATE OR REPLACE VIEW LIFECYCLE_EVENTS_LOAD_ERRORS
COMMENT = 'Malformed lines of LIFECYCLE_EVENTS_COPY (PAYLOAD IS NULL). Managed by Airflow.'
AS
SELECT
    _LANDING_DATE,
    _FILE_NAME,
    _FILE_ROW_NUMBER,
    RAW_LINE,
    _AIRFLOW_RUN_ID,
    _LOADED_AT
FROM LIFECYCLE_EVENTS_COPY
WHERE PAYLOAD IS NULL;
