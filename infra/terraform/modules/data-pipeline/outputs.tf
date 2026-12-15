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
