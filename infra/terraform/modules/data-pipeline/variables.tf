variable "name_prefix" {
  description = "Prefix for resource names, e.g. mpr-dev."
  type        = string
}

variable "lake_bucket_arn" {
  description = "ARN of the data lake bucket (from the storage module)."
  type        = string
}

variable "lake_bucket_name" {
  description = "Name of the data lake bucket (LAKE_BUCKET in the task)."
  type        = string
  default     = ""
}

variable "ecr_repository_url" {
  description = "ECR repository URL of the pipeline image."
  type        = string
  default     = ""
}

variable "ecr_repository_arn" {
  description = "ECR repository ARN of the pipeline image (the execution role may pull only from it)."
  type        = string
  default     = ""
}

variable "image_tag" {
  description = "Pipeline image tag (a git commit) to run. Empty: no task definition and no schedule."
  type        = string
  default     = ""
}

variable "snowflake_account" {
  description = "Snowflake account identifier (ORG-ACCOUNT). Not a secret; the key is in Secrets Manager."
  type        = string
  default     = ""
}

variable "subnet_ids" {
  description = "Public subnets for the task (it gets a public IP; there is no NAT)."
  type        = list(string)
  default     = []
}

variable "security_group_id" {
  description = "Security group of the task (no inbound, HTTPS out)."
  type        = string
  default     = ""
}

variable "alerts_topic_arn" {
  description = "SNS topic for failure alerts (used when alerts_enabled)."
  type        = string
  default     = ""
}

variable "alerts_enabled" {
  description = "Send failure alerts to alerts_topic_arn. A plain flag, because count can't depend on an ARN that is only known after apply."
  type        = bool
  default     = false
}

variable "schedule_expression" {
  description = "EventBridge schedule for the monthly run. LEIE is posted around the 10th; run on the 12th at 09:00 UTC."
  type        = string
  default     = "cron(0 9 12 * ? *)"
}

variable "schedule_enabled" {
  description = "Whether the monthly EventBridge schedule is active."
  type        = bool
  default     = true
}

variable "task_cpu" {
  description = "Fargate task CPU units for the pipeline (1024 = 1 vCPU)."
  type        = number
  default     = 2048
}

variable "task_memory" {
  description = "Fargate task memory (MiB). Scoring 2022-2024 peaked at 6.1 GB in the container test."
  type        = number
  default     = 12288
}

variable "log_retention_days" {
  description = "CloudWatch log retention for the pipeline task."
  type        = number
  default     = 30
}

variable "postgres_host" {
  description = "RDS hostname while the app is up (M8): the monthly run also loads the export there. Empty: stop at S3."
  type        = string
  default     = ""
}

variable "db_passwords_secret_arn" {
  description = "Secret with the database role passwords (the pipeline uses the loader one)."
  type        = string
  default     = ""
}
