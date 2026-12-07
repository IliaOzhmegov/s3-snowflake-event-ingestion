INSERT INTO
    LOAD_AUDIT (
        PIPELINE,
        LANDING_DATE,
        AIRFLOW_RUN_ID,
        FILES_LISTED,
        FILES_LOADED_THIS_RUN,
        FILES_IN_TABLE,
        FILES_OUT_OF_SIZE_BOUNDS,
        ROWS_TOTAL,
        ROWS_MALFORMED,
        DUPLICATE_EVENTS,
        LATE_EVENTS,
        STATUS,
        MESSAGES
    )
SELECT
    '{{ pipeline }}',
    '{{ landing_date }}'::DATE,
    '{{ run_id }}',
    {{ files_listed }},
    {{ files_loaded_this_run }},
    {{ files_in_table }},
    {{ files_out_of_size_bounds }},
    {{ rows_total }},
    {{ rows_malformed }},
    {{ duplicate_events }},
    {{ late_events }},
    '{{ status }}',
    '{{ messages }}';
