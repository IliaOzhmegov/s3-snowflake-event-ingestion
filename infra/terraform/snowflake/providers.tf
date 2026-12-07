# Least privilege per object type, following Snowflake's system-role model:
#   SYSADMIN      -> warehouse, database, schema (objects)
#   SECURITYADMIN -> roles, users, grants      (access)
# Auth: key pair (SNOWFLAKE_JWT) as the TERRAFORM_SVC service user. Browser SSO needs a SAML identity
# provider, which a fresh trial account doesn't have, and password-only logins are blocked by MFA policy.
# TERRAFORM_SVC is bootstrapped once by an admin: `task sf:bootstrap-sql` (ADR 0019).

locals {
  terraform_private_key = file(var.private_key_path)
}

provider "snowflake" {
  alias             = "sysadmin"
  organization_name = var.organization_name
  account_name      = var.account_name
  user              = var.user
  authenticator     = "SNOWFLAKE_JWT"
  private_key       = local.terraform_private_key
  role              = "SYSADMIN"
}

provider "snowflake" {
  alias             = "securityadmin"
  organization_name = var.organization_name
  account_name      = var.account_name
  user              = var.user
  authenticator     = "SNOWFLAKE_JWT"
  private_key       = local.terraform_private_key
  role              = "SECURITYADMIN"
}
