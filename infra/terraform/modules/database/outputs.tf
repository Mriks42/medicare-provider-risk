output "address" {
  description = "Hostname of the database (empty while the app is down)."
  value       = var.enabled ? aws_db_instance.this[0].address : ""
}

output "port" {
  description = "Database port."
  value       = 5432
}

output "db_name" {
  description = "Database name."
  value       = "mpr"
}

output "master_secret_arn" {
  description = "ARN of the RDS-managed master credentials secret (the ARN, not the password). Bootstrap only."
  value       = var.enabled ? aws_db_instance.this[0].master_user_secret[0].secret_arn : ""
}

output "instance_identifier" {
  description = "RDS instance identifier."
  value       = var.enabled ? aws_db_instance.this[0].identifier : ""
}
