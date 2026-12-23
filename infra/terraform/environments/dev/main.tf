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

  # M8 alarms: API 5xx, worker errors
  app_enabled           = var.app_enabled
  api_id                = module.app.api_id
  worker_log_group_name = module.app.worker_log_group_name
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

  # M8: while the app is up, the monthly run also loads the export into RDS
  postgres_host           = module.database.address
  db_passwords_secret_arn = module.app.db_passwords_secret_arn
}

# VPC, public/private subnets, S3 gateway endpoint, pipeline security group (M5). No NAT gateway.
module "network" {
  source = "../../modules/network"

  name_prefix = local.name_prefix
}

# Hourly-billed parts are gated by app_enabled (make app-up / app-down), M8.
module "database" {
  source = "../../modules/database"

  name_prefix         = local.name_prefix
  enabled             = var.app_enabled
  subnet_ids          = module.network.private_subnet_ids
  security_group_id   = module.network.app_security_group_ids["rds"]
  snapshot_identifier = var.db_snapshot_identifier
}

module "app" {
  source = "../../modules/app"

  name_prefix = local.name_prefix
  enabled     = var.app_enabled
  installed   = var.app_installed
  image_tag   = var.app_image_tag

  ecr_repository_urls = module.storage.ecr_repository_urls
  ecr_repository_arns = module.storage.ecr_repository_arns
  cluster_arn         = module.data_pipeline.cluster_arn
  vpc_id              = module.network.vpc_id
  public_subnet_ids   = module.network.public_subnet_ids
  security_group_ids  = module.network.app_security_group_ids
  lake_bucket_name    = module.storage.lake_bucket_name
  lake_bucket_arn     = module.storage.lake_bucket_arn

  db_address                     = module.database.address
  db_master_secret_arn           = module.database.master_secret_arn
  snowflake_agent_key_secret_arn = module.data_pipeline.snowflake_agent_key_secret_arn
  snowflake_account              = var.snowflake_account

  mask_provider_names = var.mask_provider_names
  llm_model           = var.llm_model
  worker_use_spot     = var.worker_use_spot
}

module "frontend" {
  source = "../../modules/frontend"

  name_prefix       = local.name_prefix
  api_origin_domain = module.app.api_domain
}

module "ci" {
  source = "../../modules/ci"

  name_prefix       = local.name_prefix
  github_repository = var.github_repository
}
