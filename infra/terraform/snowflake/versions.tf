terraform {
  required_version = ">= 1.6"

  required_providers {
    snowflake = {
      source  = "snowflakedb/snowflake"
      version = "~> 2.24"
    }
  }

  # Local state for manual deploys from a laptop (state files are git-ignored).
  # Shared environments use a remote backend, e.g.:
  # backend "s3" { bucket = "<tf-state-bucket>" key = "snowflake/<env>.tfstate" region = "eu-central-1" use_lockfile = true }
}
