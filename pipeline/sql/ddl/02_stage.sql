-- External stage over the landing prefix; access via the storage integration (no keys).
CREATE STAGE IF NOT EXISTS EVENTS_STAGE
    URL = '{{ stage_url }}'
    STORAGE_INTEGRATION = {{ storage_integration }}
    FILE_FORMAT = (FORMAT_NAME = 'NDJSON_LINES')
    COMMENT
    = 'Operational event files: <url>/dt=YYYY-MM-DD/<file>. Managed by the events_copy_into DAG.';
