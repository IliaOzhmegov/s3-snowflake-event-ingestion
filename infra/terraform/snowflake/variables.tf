# ---------- connection ----------
variable "organization_name" {
  description = "Snowflake organization name (Snowsight > account menu > Account details)."
  type        = string
}

variable "account_name" {
  description = "Snowflake account name within the organization."
  type        = string
}

variable "user" {
  description = "Service user Terraform authenticates as (key pair; holds SYSADMIN + SECURITYADMIN)."
  type        = string
  default     = "TERRAFORM_SVC"
}

variable "private_key_path" {
  description = "Unencrypted PKCS#8 private key of var.user. Generate with `task sf:keygen`."
  type        = string
  default     = "../../../.secrets/terraform_svc_rsa_key.p8"
}

variable "developer_users" {
  description = "Human users granted the developer role (reads GROVER_RAW; see ADR 0018 for dev clones)."
  type        = list(string)
  default     = []
}

# ---------- naming ----------
variable "name_prefix" {
  description = <<-EOT
    Environment prefix for every object name (ADR 0016). Production: "" -> GROVER_RAW.
    Shared non-prod environments: e.g. STAGING -> STAGING_GROVER_RAW.
    Personal dev databases would be zero-copy clones, not Terraform environments (ADR 0018, designed).
  EOT
  type        = string

  validation {
    condition     = can(regex("^([A-Z][A-Z0-9_]*[A-Z0-9])?$", var.name_prefix))
    error_message = "Use UPPER_SNAKE_CASE (or empty for production)."
  }
}

variable "source_schema" {
  description = "Schema named after the source system that emits the events."
  type        = string
  default     = "OPERATIONAL_EVENTS"
}

# ---------- sizing / cost ----------
variable "warehouse_size" {
  type    = string
  default = "XSMALL"
}

variable "warehouse_auto_suspend_seconds" {
  type    = number
  default = 60
}

variable "transient_database" {
  description = "Transient = no Fail-safe storage cost. False for production."
  type        = bool
  default     = false
}

variable "data_retention_days" {
  description = "Time Travel retention in days (7+ for production)."
  type        = number
  default     = 7
}

# ---------- service user ----------
variable "airflow_public_key_path" {
  description = "PEM public key of the Airflow service user (key pair auth). Generate with `task sf:keygen`."
  type        = string
  default     = "../../../.secrets/airflow_svc_rsa_key.pub"
}
