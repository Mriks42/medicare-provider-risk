variable "name_prefix" {
  description = "Prefix for resource names, e.g. mpr-dev."
  type        = string
}

variable "enabled" {
  description = "Create the RDS instance. false = app-down (final snapshot, then delete)."
  type        = bool
  default     = false
}

variable "instance_class" {
  description = "Smallest Graviton class."
  type        = string
  default     = "db.t4g.micro"
}

variable "allocated_storage" {
  description = "Allocated storage in GB (gp3)."
  type        = number
  default     = 20
}

variable "backup_retention_days" {
  description = "Automated backup retention in days (kept minimal)."
  type        = number
  default     = 1
}

variable "engine_version" {
  description = "PostgreSQL major version."
  type        = string
  default     = "17"
}

variable "subnet_ids" {
  description = "Private subnets for the DB subnet group."
  type        = list(string)
}

variable "security_group_id" {
  description = "Security group of the instance (inbound 5432 from the app and pipeline only)."
  type        = string
}

variable "snapshot_identifier" {
  description = "Restore from this snapshot when the instance is created (app-up). Empty: a new, empty database."
  type        = string
  default     = ""
}
