output "database" {
  value = snowflake_database.raw.name
}

output "schema" {
  value = snowflake_schema.source.fully_qualified_name
}

output "warehouse" {
  value = snowflake_warehouse.ingest.name
}

output "loader_role" {
  value = snowflake_account_role.loader.name
}

output "reader_role" {
  value = snowflake_account_role.reader.name
}

output "airflow_user" {
  value = snowflake_service_user.airflow.name
}

output "developer_role" {
  value = snowflake_account_role.developer.name
}
