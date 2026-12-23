variable "region" {
  description = "AWS region. Must match the Snowflake account region (AWS_US_EAST_2)."
  type        = string
  default     = "us-east-2"
}

variable "aws_account_id" {
  description = "Expected AWS account ID. When set, the provider refuses any other account."
  type        = string
  default     = ""
}

variable "project" {
  description = "Short project prefix used in resource names."
  type        = string
  default     = "mpr"
}

variable "environment" {
  description = "Environment name."
  type        = string
  default     = "dev"
}

variable "owner" {
  description = "Value of the Owner tag."
  type        = string
  default     = "unassigned"
}

variable "app_enabled" {
  description = "Whether the hourly-billed app resources (RDS, ECS services, HTTP API, VPC Link) exist. make app-up / app-down toggle this."
  type        = bool
  default     = false
}

variable "app_installed" {
  description = "Whether the app's always-kept parts (secrets, execution roles) exist. make app-destroy sets false; make app-up sets true again."
  type        = bool
  default     = true

  validation {
    condition     = var.app_installed || !var.app_enabled
    error_message = "app_enabled needs app_installed."
  }
}

variable "budget_limit_usd" {
  description = "Monthly AWS cost budget in USD."
  type        = number
  default     = 25
}

variable "budget_alert_email" {
  description = "Email for budget and alarm notifications."
  type        = string
}

variable "snowflake_storage_aws_iam_user_arn" {
  description = "STORAGE_AWS_IAM_USER_ARN from DESC INTEGRATION MPR_S3_INT (setup.sql Part B). Empty until the handshake."
  type        = string
  default     = ""
}

variable "snowflake_storage_external_id" {
  description = "STORAGE_AWS_EXTERNAL_ID from DESC INTEGRATION MPR_S3_INT (setup.sql Part B). Empty until the handshake."
  type        = string
  default     = ""
}

variable "github_repository" {
  description = "GitHub repository (owner/name) allowed to deploy via OIDC. Empty until M8."
  type        = string
  default     = ""
}

variable "pipeline_image_tag" {
  description = "Pipeline image tag in ECR (a git commit). Empty: no task definition and no schedule. `make tf-plan PIPELINE_TAG=<commit>` sets it."
  type        = string
  default     = ""
}

variable "snowflake_account" {
  description = "Snowflake account identifier (ORG-ACCOUNT) for the pipeline task. Same value as SNOWFLAKE_ACCOUNT in .env."
  type        = string
  default     = ""
}

variable "pipeline_schedule_enabled" {
  description = "Whether EventBridge starts the pipeline monthly (12th, 09:00 UTC)."
  type        = bool
  default     = true
}

variable "pipeline_task_cpu" {
  description = "Pipeline task CPU units (2048 = 2 vCPU)."
  type        = number
  default     = 2048
}

variable "pipeline_task_memory" {
  description = "Pipeline task memory in MiB. Scoring three years peaked at 6.1 GB in the container test; 12 GB leaves room for a fourth year."
  type        = number
  default     = 12288
}

# ---------------------------------------------------------------------------
# M8: the app
# ---------------------------------------------------------------------------
variable "app_image_tag" {
  description = "Tag of the api and worker images in ECR (the git commit). Required when app_enabled."
  type        = string
  default     = ""

  validation {
    condition     = !var.app_enabled || var.app_image_tag != ""
    error_message = "app_enabled needs app_image_tag (make app-up sets it)."
  }
}

variable "db_snapshot_identifier" {
  description = "Restore RDS from this snapshot when it is created (make app-up finds the newest). Empty: a new database."
  type        = string
  default     = ""
}

variable "mask_provider_names" {
  description = "Demo mode in AWS: pseudonyms instead of provider names, NPIs, cities and ZIPs."
  type        = bool
  default     = true
}

variable "llm_model" {
  description = "Claude model for Ask the data and briefs."
  type        = string
  default     = "claude-haiku-5-5"
}

variable "worker_use_spot" {
  description = "Run the worker on FARGATE_SPOT (about 70% cheaper)."
  type        = bool
  default     = false
}
