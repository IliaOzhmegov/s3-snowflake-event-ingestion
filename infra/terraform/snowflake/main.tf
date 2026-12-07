locals {
  p = var.name_prefix == "" ? "" : "${var.name_prefix}_"

  database_name  = "${local.p}GROVER_RAW"
  warehouse_name = "${local.p}GROVER_INGEST_WH"
  loader_role    = "${local.p}GROVER_RAW_LOADER"
  reader_role    = "${local.p}GROVER_RAW_READER"
  airflow_user   = "${local.p}GROVER_AIRFLOW_SVC"

  # PEM body only: Snowflake expects the key without header/footer lines.
  airflow_public_key = join("", [
    for line in split("\n", trimspace(file(var.airflow_public_key_path))) :
    line if !startswith(line, "-----")
  ])
}

# ---------- objects (SYSADMIN) ----------
resource "snowflake_warehouse" "ingest" {
  provider            = snowflake.sysadmin
  name                = local.warehouse_name
  warehouse_size      = var.warehouse_size
  auto_suspend        = var.warehouse_auto_suspend_seconds
  auto_resume         = "true"
  initially_suspended = true
  comment             = "Ingestion compute for S3 -> Snowflake loads (Airflow). Managed by Terraform."
}

resource "snowflake_database" "raw" {
  provider                    = snowflake.sysadmin
  name                        = local.database_name
  is_transient                = var.transient_database
  data_retention_time_in_days = var.data_retention_days
  comment                     = "Raw layer: source data as delivered, append-only, no business logic. Managed by Terraform."
}

resource "snowflake_schema" "source" {
  provider            = snowflake.sysadmin
  database            = snowflake_database.raw.name
  name                = var.source_schema
  with_managed_access = true
  comment             = "Operational lifecycle events from the rental platform (S3 landing zone). Managed by Terraform."
}
