# This stack links the two clouds, so it needs both providers (ADR 0020).
provider "aws" {
  region = data.terraform_remote_state.aws.outputs.region

  default_tags {
    tags = {
      project     = "grover-event-ingestion"
      environment = var.environment
      managed_by  = "terraform"
      stack       = "infra/terraform/s3_integration"
    }
  }
}

locals {
  terraform_private_key = file(var.private_key_path)
}

# CREATE INTEGRATION is granted to SYSADMIN in bootstrap.sql, so ACCOUNTADMIN is never used by automation.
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
