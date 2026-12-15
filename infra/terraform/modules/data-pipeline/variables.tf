variable "name_prefix" {
  description = "Prefix for resource names, e.g. mpr-dev."
  type        = string
}

variable "lake_bucket_arn" {
  description = "ARN of the data lake bucket (from the storage module)."
  type        = string
}

variable "schedule_expression" {
  description = "EventBridge schedule for the monthly run. LEIE is posted around the 10th; run on the 12th at 09:00 UTC."
  type        = string
  default     = "cron(0 9 12 * ? *)"
}

variable "schedule_enabled" {
  description = "Whether the monthly EventBridge schedule is active. Turned on in M5."
  type        = bool
  default     = false
}

variable "task_cpu" {
  description = "Fargate task CPU units for the pipeline (1024 = 1 vCPU)."
  type        = number
  default     = 1024
}

variable "task_memory" {
  description = "Fargate task memory (MiB) for the pipeline."
  type        = number
  default     = 4096
}
