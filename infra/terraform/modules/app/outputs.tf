output "api_endpoint" {
  description = "API Gateway endpoint (CloudFront forwards /api/* here). Empty while the app is down."
  value       = var.enabled ? aws_apigatewayv2_api.this[0].api_endpoint : ""
}

output "api_domain" {
  description = "API Gateway hostname for the CloudFront origin. Empty while the app is down."
  value       = var.enabled ? replace(aws_apigatewayv2_api.this[0].api_endpoint, "https://", "") : ""
}

output "api_id" {
  description = "API Gateway API id (alarms)."
  value       = var.enabled ? aws_apigatewayv2_api.this[0].id : ""
}

output "worker_log_group_name" {
  description = "Worker log group (error alarm)."
  value       = aws_cloudwatch_log_group.this["worker"].name
}

output "secret_names" {
  description = "Secrets to fill with `make app-secrets` (names only)."
  value = var.installed ? {
    app_config   = aws_secretsmanager_secret.app_config[0].name
    anthropic    = aws_secretsmanager_secret.anthropic[0].name
    db_passwords = aws_secretsmanager_secret.db_passwords[0].name
  } : {}
}

output "db_passwords_secret_arn" {
  description = "ARN of the database passwords secret (the pipeline reads the loader password). Empty when not installed."
  value       = local.secret_arn.db_passwords
}

output "bootstrap_task_definition_arn" {
  description = "One-off task: database roles and the demo user."
  value       = var.enabled ? aws_ecs_task_definition.bootstrap[0].arn : ""
}
