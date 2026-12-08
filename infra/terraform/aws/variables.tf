variable "region" {
  description = "Same region as the Snowflake account (no cross-region transfer)."
  type        = string
  default     = "eu-central-1"
}

variable "environment" {
  type = string
}

variable "bucket_name" {
  description = "Landing bucket name. Single source: S3_BUCKET in .env (Taskfile passes it as TF_VAR_bucket_name)."
  type        = string
  validation {
    condition     = can(regex("^[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]$", var.bucket_name))
    error_message = "bucket_name must be a valid S3 bucket name (3-63 chars, lowercase letters, digits, dots, hyphens)."
  }
}

variable "noncurrent_version_retention_days" {
  description = "Versioning protects against accidental overwrite/delete; old versions expire after this."
  type        = number
  default     = 30
}
