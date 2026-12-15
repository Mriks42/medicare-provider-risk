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
