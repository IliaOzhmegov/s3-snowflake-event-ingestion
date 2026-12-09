# Developer role: reads GROVER_RAW through the reader role (README "Verify"). It is also the intended owner of
# personal zero-copy clones (ADR 0018, designed, not implemented).

resource "snowflake_account_role" "developer" {
  provider = snowflake.securityadmin
  name     = "${local.p}GROVER_RAW_DEVELOPER"
  comment  = "Owns developer zero-copy clones of ${snowflake_database.raw.name} (e.g. DEV_IO_GROVER_RAW)."
}

# SYSADMIN inherits it, so the clone script (run as SYSADMIN) can hand ownership over and still manage it.
resource "snowflake_grant_account_role" "developer_to_sysadmin" {
  provider         = snowflake.securityadmin
  role_name        = snowflake_account_role.developer.name
  parent_role_name = "SYSADMIN"
}

# Developers read the raw layer (e.g. the README's verify queries) through the reader role.
resource "snowflake_grant_account_role" "reader_to_developer" {
  provider         = snowflake.securityadmin
  role_name        = snowflake_account_role.reader.name
  parent_role_name = snowflake_account_role.developer.name
}

resource "snowflake_grant_account_role" "developer_to_user" {
  for_each  = toset(var.developer_users)
  provider  = snowflake.securityadmin
  role_name = snowflake_account_role.developer.name
  user_name = each.value
}

resource "snowflake_grant_privileges_to_account_role" "developer_warehouse" {
  provider          = snowflake.securityadmin
  account_role_name = snowflake_account_role.developer.name
  privileges        = ["USAGE"]
  on_account_object {
    object_type = "WAREHOUSE"
    object_name = snowflake_warehouse.ingest.name
  }
}
