# ---------- roles (SECURITYADMIN) ----------
resource "snowflake_account_role" "loader" {
  provider = snowflake.securityadmin
  name     = local.loader_role
  comment  = "Writes the raw layer: creates/loads tables, file formats, stages, pipes. Used by Airflow."
}

resource "snowflake_account_role" "reader" {
  provider = snowflake.securityadmin
  name     = local.reader_role
  comment  = "Read-only access to the raw layer (dbt, analysts)."
}

# Custom roles roll up to SYSADMIN so admins keep visibility of everything they create.
resource "snowflake_grant_account_role" "loader_to_sysadmin" {
  provider         = snowflake.securityadmin
  role_name        = snowflake_account_role.loader.name
  parent_role_name = "SYSADMIN"
}

resource "snowflake_grant_account_role" "reader_to_sysadmin" {
  provider         = snowflake.securityadmin
  role_name        = snowflake_account_role.reader.name
  parent_role_name = "SYSADMIN"
}

# ---------- loader privileges ----------
resource "snowflake_grant_privileges_to_account_role" "loader_warehouse" {
  provider          = snowflake.securityadmin
  account_role_name = snowflake_account_role.loader.name
  privileges        = ["USAGE", "OPERATE"]
  on_account_object {
    object_type = "WAREHOUSE"
    object_name = snowflake_warehouse.ingest.name
  }
}

resource "snowflake_grant_privileges_to_account_role" "loader_database" {
  provider          = snowflake.securityadmin
  account_role_name = snowflake_account_role.loader.name
  privileges        = ["USAGE"]
  on_account_object {
    object_type = "DATABASE"
    object_name = snowflake_database.raw.name
  }
}

resource "snowflake_grant_privileges_to_account_role" "loader_schema" {
  provider          = snowflake.securityadmin
  account_role_name = snowflake_account_role.loader.name
  privileges = [
    "USAGE",
    "CREATE TABLE",
    "CREATE VIEW",
    "CREATE FILE FORMAT",
    "CREATE STAGE",
    "CREATE PIPE",
  ]
  on_schema {
    schema_name = snowflake_schema.source.fully_qualified_name
  }
}

# ---------- reader privileges ----------
resource "snowflake_grant_privileges_to_account_role" "reader_database" {
  provider          = snowflake.securityadmin
  account_role_name = snowflake_account_role.reader.name
  privileges        = ["USAGE"]
  on_account_object {
    object_type = "DATABASE"
    object_name = snowflake_database.raw.name
  }
}

resource "snowflake_grant_privileges_to_account_role" "reader_schema" {
  provider          = snowflake.securityadmin
  account_role_name = snowflake_account_role.reader.name
  privileges        = ["USAGE"]
  on_schema {
    schema_name = snowflake_schema.source.fully_qualified_name
  }
}

resource "snowflake_grant_privileges_to_account_role" "reader_future_tables" {
  provider          = snowflake.securityadmin
  account_role_name = snowflake_account_role.reader.name
  privileges        = ["SELECT"]
  on_schema_object {
    future {
      object_type_plural = "TABLES"
      in_schema          = snowflake_schema.source.fully_qualified_name
    }
  }
}

resource "snowflake_grant_privileges_to_account_role" "reader_future_views" {
  provider          = snowflake.securityadmin
  account_role_name = snowflake_account_role.reader.name
  privileges        = ["SELECT"]
  on_schema_object {
    future {
      object_type_plural = "VIEWS"
      in_schema          = snowflake_schema.source.fully_qualified_name
    }
  }
}

# ---------- Airflow service user (key pair, no password) ----------
resource "snowflake_service_user" "airflow" {
  provider          = snowflake.securityadmin
  name              = local.airflow_user
  rsa_public_key    = local.airflow_public_key
  default_role      = snowflake_account_role.loader.name
  default_warehouse = snowflake_warehouse.ingest.name
  default_namespace = "${snowflake_database.raw.name}.${snowflake_schema.source.name}"
  comment           = "Airflow ingestion (key pair auth). Managed by Terraform."
}

resource "snowflake_grant_account_role" "loader_to_airflow" {
  provider  = snowflake.securityadmin
  role_name = snowflake_account_role.loader.name
  user_name = snowflake_service_user.airflow.name
}
