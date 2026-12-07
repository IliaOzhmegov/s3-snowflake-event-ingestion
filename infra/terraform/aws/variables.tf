variable "region" {
  description = "Same region as the Snowflake account (no cross-region transfer)."
  type        = string
  default     = "eu-central-1"
}

variable "environment" {
  type = string
}

variable "bucket_name_prefix" {
  description = "Bucket name = <environment>-<prefix>-<account id> (S3 names are global; the account id keeps them unique)."
  type        = string
  default     = "grover-operational-events"
}

variable "noncurrent_version_retention_days" {
  description = "Versioning protects against accidental overwrite/delete; old versions expire after this."
  type        = number
  default     = 30
}
