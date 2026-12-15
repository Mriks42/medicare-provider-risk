locals {
  name_prefix = "${var.project}-${var.environment}"

  tags = {
    Project     = "medicare-provider-risk"
    Environment = var.environment
    Owner       = var.owner
    CostCenter  = var.project
    ManagedBy   = "terraform"
    Repository  = "medicare-provider-risk"
  }
}

# Always on, low cost: data foundation (M1).
module "storage" {
  source = "../../modules/storage"

  name_prefix                        = local.name_prefix
  snowflake_storage_aws_iam_user_arn = var.snowflake_storage_aws_iam_user_arn
  snowflake_storage_external_id      = var.snowflake_storage_external_id
}

module "monitoring" {
  source = "../../modules/monitoring"

  name_prefix        = local.name_prefix
  budget_limit_usd   = var.budget_limit_usd
  budget_alert_email = var.budget_alert_email
}

# Secrets and IAM in M1; ECS task, monthly schedule and failure alerts in M5.
module "data_pipeline" {
  source = "../../modules/data-pipeline"

  name_prefix        = local.name_prefix
  lake_bucket_arn    = module.storage.lake_bucket_arn
  lake_bucket_name   = module.storage.lake_bucket_name
  ecr_repository_url = module.storage.ecr_repository_urls["pipeline"]
  ecr_repository_arn = module.storage.ecr_repository_arns["pipeline"]
  image_tag          = var.pipeline_image_tag
  snowflake_account  = var.snowflake_account
  subnet_ids         = module.network.public_subnet_ids
  security_group_id  = module.network.pipeline_security_group_id
  alerts_topic_arn   = module.monitoring.alerts_topic_arn
  alerts_enabled     = true
  schedule_enabled   = var.pipeline_schedule_enabled
  task_cpu           = var.pipeline_task_cpu
  task_memory        = var.pipeline_task_memory
}

# VPC, public/private subnets, S3 gateway endpoint, pipeline security group (M5). No NAT gateway.
module "network" {
  source = "../../modules/network"

  name_prefix = local.name_prefix
}

# Hourly-billed parts are gated by app_enabled (make app-up / app-down), M8.
module "database" {
  source = "../../modules/database"

  name_prefix = local.name_prefix
  enabled     = var.app_enabled
}

module "app" {
  source = "../../modules/app"

  name_prefix = local.name_prefix
  enabled     = var.app_enabled
}

module "frontend" {
  source = "../../modules/frontend"

  name_prefix = local.name_prefix
}

module "ci" {
  source = "../../modules/ci"

  name_prefix       = local.name_prefix
  github_repository = var.github_repository
}
