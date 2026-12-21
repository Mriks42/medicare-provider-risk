variable "name_prefix" {
  description = "Prefix for resource names, e.g. mpr-dev."
  type        = string
}

variable "budget_limit_usd" {
  description = "Monthly AWS cost budget in USD (measured without credits)."
  type        = number
  default     = 25
}

variable "budget_alert_email" {
  description = "Email address for budget and alarm notifications. Set it in terraform.tfvars (git-ignored)."
  type        = string
}

variable "alert_email" {
  description = "Email for pipeline alerts. Empty: the budget alert address."
  type        = string
  default     = ""
}

variable "app_enabled" {
  description = "The app is up (API alarm present)."
  type        = bool
  default     = false
}

variable "api_id" {
  description = "API Gateway API id (empty while the app is down)."
  type        = string
  default     = ""
}

variable "worker_log_group_name" {
  description = "Worker log group for the error metric filter."
  type        = string
}
