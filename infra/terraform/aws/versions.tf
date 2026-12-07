terraform {
  required_version = ">= 1.6"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.75"
    }
  }

  # Local state for manual deploys from a laptop (git-ignored). Shared envs: S3 backend with locking.
}
