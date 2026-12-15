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
  description = "Run the worker on FARGATE_SPOT. The job queue retries interrupted jobs."
  type        = bool
  default     = true
}
