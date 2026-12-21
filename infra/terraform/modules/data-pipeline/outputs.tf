output "snowflake_pipeline_key_secret_name" {
  description = "Secrets Manager name for the pipeline user's private key (value set with the AWS CLI)."
  value       = aws_secretsmanager_secret.snowflake_pipeline_key.name
}

output "snowflake_agent_key_secret_name" {
  description = "Secrets Manager name for the agent user's private key (value set with the AWS CLI)."
  value       = aws_secretsmanager_secret.snowflake_agent_key.name
}

output "pipeline_lake_policy_arn" {
  description = "Managed policy with the pipeline's lake permissions (reused by the M5 task role)."
  value       = aws_iam_policy.pipeline_lake.arn
}

output "pipeline_local_role_arn" {
  description = "Role the laptop assumes for pipeline runs (AWS profile mpr-pipeline)."
  value       = aws_iam_role.pipeline_local.arn
}

output "cluster_name" {
  description = "ECS cluster of the pipeline task (and of the app services in M8)."
  value       = aws_ecs_cluster.this.name
}

output "cluster_arn" {
  description = "ECS cluster ARN."
  value       = aws_ecs_cluster.this.arn
}

output "task_definition_arn" {
  description = "Pipeline task definition (with revision); empty until an image tag is set."
  value       = local.task_enabled ? aws_ecs_task_definition.pipeline[0].arn : ""
}

output "log_group_name" {
  description = "CloudWatch log group of the pipeline task."
  value       = aws_cloudwatch_log_group.pipeline.name
}

output "schedule_rule_name" {
  description = "EventBridge rule that starts the monthly run; empty until an image tag is set."
  value       = local.task_enabled ? aws_cloudwatch_event_rule.monthly[0].name : ""
}

output "snowflake_agent_key_secret_arn" {
  description = "ARN of the agent user's private key secret (the app's worker injects it)."
  value       = aws_secretsmanager_secret.snowflake_agent_key.arn
}
