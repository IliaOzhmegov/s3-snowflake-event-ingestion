variable "organization_name" {
  type = string
}

variable "account_name" {
  type = string
}

variable "user" {
  type    = string
  default = "TERRAFORM_SVC"
}

variable "private_key_path" {
  type    = string
  default = "../../../.secrets/terraform_svc_rsa_key.p8"
}

variable "environment" {
  type = string
}

variable "s3_prefix" {
  description = "Only this prefix of the bucket is readable by Snowflake. Single source: S3_PREFIX in .env."
  type        = string
  default     = "events"
}

variable "iam_role_name" {
  type    = string
  default = "grover-snowflake-s3-read"
}

variable "integration_name" {
  type    = string
  default = "GROVER_RAW_S3_INTEGRATION"
}
