variable "name_prefix" {
  description = "Prefix for resource names, e.g. mpr-dev."
  type        = string
}

variable "enabled" {
  description = "Create the hourly-billed app resources. false = app-down."
  type        = bool
  default     = false
}

variable "api_cpu" {
  description = "Fargate CPU units for the API task (256 = 0.25 vCPU)."
  type        = number
  default     = 256
}

variable "api_memory" {
  description = "Fargate memory (MiB) for the API task."
  type        = number
  default     = 512
}

variable "worker_cpu" {
  description = "Fargate CPU units for the worker task."
  type        = number
  default     = 256
}

variable "worker_memory" {
  description = "Fargate memory (MiB) for the worker task (room for the embedding model)."
  type        = number
  default     = 1024
}

variable "worker_use_spot" {
  description = "Run the worker on FARGATE_SPOT (about 70% cheaper; the queue retries interrupted jobs). Off until ARM64 Spot is confirmed on this account."
  type        = bool
  default     = false
}

variable "image_tag" {
  description = "Tag of the api and worker images in ECR (the git commit)."
  type        = string
  default     = ""
}

variable "ecr_repository_urls" {
  description = "ECR repository URLs by name (api, worker)."
  type        = map(string)
}

variable "ecr_repository_arns" {
  description = "ECR repository ARNs by name (api, worker)."
  type        = map(string)
}

variable "cluster_arn" {
  description = "ECS cluster (shared with the pipeline task)."
  type        = string
}

variable "vpc_id" {
  description = "VPC of the Cloud Map namespace."
  type        = string
}

variable "public_subnet_ids" {
  description = "Public subnets for the tasks and the VPC Link (no NAT)."
  type        = list(string)
}

variable "security_group_ids" {
  description = "Security groups by name: vpc_link, api, worker."
  type        = map(string)
}

variable "lake_bucket_name" {
  description = "Lake bucket (CSV exports under exports/)."
  type        = string
}

variable "lake_bucket_arn" {
  description = "Lake bucket ARN."
  type        = string
}

variable "db_address" {
  description = "Database hostname (empty while the app is down)."
  type        = string
  default     = ""
}

variable "db_name" {
  description = "Database name."
  type        = string
  default     = "mpr"
}

variable "db_master_secret_arn" {
  description = "RDS-managed master secret (bootstrap only)."
  type        = string
  default     = ""
}

variable "snowflake_agent_key_secret_arn" {
  description = "Secret with the Snowflake agent user's private key (worker: Ask the data)."
  type        = string
}

variable "snowflake_account" {
  description = "Snowflake account identifier."
  type        = string
  default     = ""
}

variable "llm_model" {
  description = "Claude model for the AI features."
  type        = string
  default     = "claude-haiku-5-5"
}

variable "mask_provider_names" {
  description = "Demo mode: pseudonyms instead of provider names, NPIs, cities and ZIPs."
  type        = bool
  default     = true
}

variable "log_retention_days" {
  description = "CloudWatch log retention."
  type        = number
  default     = 30
}

variable "installed" {
  description = "Whether the parts kept through app-down exist (secrets, execution roles). false: make app-destroy, nothing of the app costs money. Must be true while enabled."
  type        = bool
  default     = true
}
