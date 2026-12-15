variable "name_prefix" {
  description = "Prefix for resource names, e.g. mpr-dev."
  type        = string
}

variable "github_repository" {
  description = "GitHub repository allowed to deploy, as owner/name. Empty = no CI roles."
  type        = string
  default     = ""
}
