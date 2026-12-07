# Credentials: the AWS_PROFILE from .env (IAM Identity Center SSO, `aws sso login`) - never root keys.
provider "aws" {
  region = var.region

  default_tags {
    tags = {
      project     = "grover-event-ingestion"
      environment = var.environment
      managed_by  = "terraform"
      stack       = "infra/terraform/aws"
    }
  }
}
