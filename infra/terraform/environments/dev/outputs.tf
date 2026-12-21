# Outputs never contain secret values.

output "name_prefix" {
  description = "Prefix used for resource names in this environment."
  value       = local.name_prefix
}

output "lake_bucket_name" {
  description = "Data lake bucket: set LAKE_BUCKET in .env to this."
  value       = module.storage.lake_bucket_name
}

output "snowflake_s3_role_arn" {
  description = "Use as STORAGE_AWS_ROLE_ARN in setup.sql Part B."
  value       = module.storage.snowflake_s3_role_arn
}

output "snowflake_handshake_done" {
  description = "true once terraform.tfvars has the values from DESC INTEGRATION MPR_S3_INT."
  value       = module.storage.snowflake_handshake_done
}

output "ecr_repository_urls" {
  description = "ECR repositories for the pipeline, api and worker images."
  value       = module.storage.ecr_repository_urls
}

output "pipeline_local_role_arn" {
  description = "Role for the mpr-pipeline AWS profile (laptop pipeline runs)."
  value       = module.data_pipeline.pipeline_local_role_arn
}

output "snowflake_key_secret_names" {
  description = "Secrets Manager names for the Snowflake private keys (values set with the AWS CLI)."
  value = {
    pipeline = module.data_pipeline.snowflake_pipeline_key_secret_name
    agent    = module.data_pipeline.snowflake_agent_key_secret_name
  }
}

output "budget_name" {
  description = "Monthly AWS budget."
  value       = module.monitoring.budget_name
}

output "pipeline_task" {
  description = "What `make pipeline-run-aws` needs to start the pipeline task by hand."
  value = {
    cluster         = module.data_pipeline.cluster_name
    task_definition = module.data_pipeline.task_definition_arn
    subnets         = module.network.public_subnet_ids
    security_group  = module.network.pipeline_security_group_id
    log_group       = module.data_pipeline.log_group_name
    schedule_rule   = module.data_pipeline.schedule_rule_name
  }
}

output "alerts_topic_arn" {
  description = "SNS topic for pipeline alerts (confirm the email subscription once)."
  value       = module.monitoring.alerts_topic_arn
}

# ---------------------------------------------------------------------------
# M8: the app (no secret values: names and addresses only)
# ---------------------------------------------------------------------------
output "app_url" {
  description = "The app (CloudFront)."
  value       = module.frontend.url
}

output "web_bucket_name" {
  description = "Bucket for the web build."
  value       = module.frontend.web_bucket_name
}

output "cloudfront_distribution_id" {
  description = "CloudFront distribution (invalidate after a web deploy)."
  value       = module.frontend.distribution_id
}

output "api_endpoint" {
  description = "API Gateway endpoint (empty while the app is down)."
  value       = module.app.api_endpoint
}

output "db_address" {
  description = "RDS hostname (private; empty while the app is down)."
  value       = module.database.address
}

output "db_instance_identifier" {
  description = "RDS instance identifier (empty while the app is down)."
  value       = module.database.instance_identifier
}

output "app_secret_names" {
  description = "Secrets that `make app-secrets` fills (names only)."
  value       = module.app.secret_names
}

output "ecs_cluster_name" {
  description = "ECS cluster of the pipeline task and the app services."
  value       = module.data_pipeline.cluster_name
}

output "app_task" {
  description = "What the one-off app tasks need (bootstrap, demo user, data load)."
  value = {
    bootstrap_task_definition = module.app.bootstrap_task_definition_arn
    subnets                   = module.network.public_subnet_ids
    security_groups           = module.network.app_security_group_ids
    pipeline_security_group   = module.network.pipeline_security_group_id
  }
}
