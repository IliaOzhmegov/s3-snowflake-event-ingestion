-- Read each NDJSON line as one raw string: malformed JSON can never fail or drop a load;
-- parsing happens in the COPY transformation with TRY_PARSE_JSON (ADR 0021).
CREATE FILE FORMAT IF NOT EXISTS NDJSON_LINES
    TYPE = CSV
    FIELD_DELIMITER = NONE
    RECORD_DELIMITER = '\n'
    FIELD_OPTIONALLY_ENCLOSED_BY = NONE
    ESCAPE_UNENCLOSED_FIELD = NONE
    SKIP_BLANK_LINES = TRUE
    ENCODING = 'UTF8'
    COMMENT = 'One NDJSON line per record, as delivered. Managed by the events_copy_into DAG.';
