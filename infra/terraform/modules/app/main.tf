# Module: app (M8): the API and the worker on ECS Fargate, behind an API Gateway HTTP API.
#
# App Runner replacement: App Runner is closed to new AWS customers and isn't on the Free plan.
# The API runs as an ECS Fargate service behind an API Gateway HTTP API (VPC Link + Cloud Map),
# with no load balancer and no NAT.
#
#   kept through app-down (free or a few cents; var.installed = false removes them, make app-destroy):
#   - Secrets Manager containers (values are set from the laptop with `make app-secrets`, never
#     by Terraform, so they are not in the state):
#       <prefix>/app/config      JSON: jwt_secret, demo_user_email, demo_user_password
#       <prefix>/app/anthropic   the Claude API key (worker only; empty = AI features off)
#       <prefix>/db/passwords    JSON: app, loader (the two database roles)
#   - IAM: one execution role per service (pull its image, write its logs, inject only its
#     secrets) and one task role per service (the API reads CSV exports, the worker writes them;
#     nothing else, no Snowflake or Secrets Manager access from inside the containers)
#   - CloudWatch log groups (30 days)
#   gated by var.enabled (app-down removes them):
#   - Cloud Map private DNS namespace + "api" service (SRV records, ECS keeps them current)
#   - Task definitions: api, worker, bootstrap (one-off: database roles, demo user)
#   - ECS services: api (1 task, registered in Cloud Map), worker (1 task)
#   - API Gateway HTTP API: VPC Link, HTTP_PROXY integration to Cloud Map, routes ANY /api/{proxy+}
#     and POST /api/auth/login (tighter throttling), $default stage with JSON access logs

terraform {
  required_providers {
    aws = {
      source = "hashicorp/aws"
    }
  }
}

data "aws_region" "current" {}
data "aws_caller_identity" "current" {}

locals {
  region     = data.aws_region.current.region
  account_id = data.aws_caller_identity.current.account_id
  log_groups = {
    api       = "/ecs/${var.name_prefix}/api"
    worker    = "/ecs/${var.name_prefix}/worker"
    bootstrap = "/ecs/${var.name_prefix}/bootstrap"
  }
  api_image    = "${var.ecr_repository_urls["api"]}:${var.image_tag}"
  worker_image = "${var.ecr_repository_urls["worker"]}:${var.image_tag}"
  postgres_env = [
    { name = "POSTGRES_HOST", value = var.db_address },
    { name = "POSTGRES_PORT", value = "5432" },
    { name = "POSTGRES_DB", value = var.db_name },
    { name = "POSTGRES_SSLMODE", value = "require" },
  ]
  common_env = [
    { name = "ENV", value = "aws" },
    { name = "AWS_REGION", value = local.region },
    { name = "AWS_DEFAULT_REGION", value = local.region },
    { name = "STORAGE_BACKEND", value = "s3" },
    { name = "LAKE_BUCKET", value = var.lake_bucket_name },
    { name = "MASK_PROVIDER_NAMES", value = tostring(var.mask_provider_names) },
  ]
}

# ---------------------------------------------------------------------------
# Secrets (containers only; values from `make app-secrets`)
# ---------------------------------------------------------------------------
# recovery_window_in_days = 0: after make app-destroy the names can be created again at once;
# every value comes back from .env (make app-secrets) or is generated anew.
resource "aws_secretsmanager_secret" "app_config" {
  count                   = var.installed ? 1 : 0
  name                    = "${var.name_prefix}/app/config"
  description             = "API settings: jwt_secret; demo_user_email and demo_user_password for the bootstrap"
  recovery_window_in_days = 0
}

resource "aws_secretsmanager_secret" "anthropic" {
  count                   = var.installed ? 1 : 0
  name                    = "${var.name_prefix}/app/anthropic"
  description             = "Claude API key for the worker (empty: AI features off)"
  recovery_window_in_days = 0
}

resource "aws_secretsmanager_secret" "db_passwords" {
  count                   = var.installed ? 1 : 0
  name                    = "${var.name_prefix}/db/passwords"
  description             = "Passwords of the database roles mpr_app (API, worker) and mpr_loader (pipeline)"
  recovery_window_in_days = 0
}

moved {
  from = aws_secretsmanager_secret.app_config
  to   = aws_secretsmanager_secret.app_config[0]
}

moved {
  from = aws_secretsmanager_secret.anthropic
  to   = aws_secretsmanager_secret.anthropic[0]
}

moved {
  from = aws_secretsmanager_secret.db_passwords
  to   = aws_secretsmanager_secret.db_passwords[0]
}

locals {
  secret_arn = {
    app_config   = try(aws_secretsmanager_secret.app_config[0].arn, "")
    anthropic    = try(aws_secretsmanager_secret.anthropic[0].arn, "")
    db_passwords = try(aws_secretsmanager_secret.db_passwords[0].arn, "")
  }
}

# ---------------------------------------------------------------------------
# Logs
# ---------------------------------------------------------------------------
resource "aws_cloudwatch_log_group" "this" {
  for_each          = local.log_groups
  name              = each.value
  retention_in_days = var.log_retention_days
}

# ---------------------------------------------------------------------------
# IAM
# ---------------------------------------------------------------------------
data "aws_iam_policy_document" "ecs_tasks_trust" {
  statement {
    actions = ["sts:AssumeRole"]

    principals {
      type        = "Service"
      identifiers = ["ecs-tasks.amazonaws.com"]
    }

    condition {
      test     = "StringEquals"
      variable = "aws:SourceAccount"
      values   = [local.account_id]
    }
  }
}

locals {
  # what each service's ECS agent may read: its image repository, its log group, its secrets
  execution = {
    api = {
      repo    = var.ecr_repository_arns["api"]
      logs    = [aws_cloudwatch_log_group.this["api"].arn]
      secrets = [local.secret_arn.app_config, local.secret_arn.db_passwords]
    }
    worker = {
      repo = var.ecr_repository_arns["worker"]
      logs = [aws_cloudwatch_log_group.this["worker"].arn]
      secrets = [
        local.secret_arn.anthropic,
        local.secret_arn.db_passwords,
        var.snowflake_agent_key_secret_arn,
      ]
    }
    bootstrap = {
      repo = var.ecr_repository_arns["api"]
      logs = [aws_cloudwatch_log_group.this["bootstrap"].arn]
      secrets = compact([
        local.secret_arn.app_config,
        local.secret_arn.db_passwords,
        var.db_master_secret_arn,
      ])
    }
  }
}

resource "aws_iam_role" "execution" {
  for_each           = var.installed ? local.execution : {}
  name               = "${var.name_prefix}-${each.key}-execution"
  description        = "ECS agent for the ${each.key} task: pull its image, write its logs, inject its secrets."
  assume_role_policy = data.aws_iam_policy_document.ecs_tasks_trust.json
}

data "aws_iam_policy_document" "execution" {
  for_each = var.installed ? local.execution : {}

  statement {
    sid       = "EcrAuth"
    actions   = ["ecr:GetAuthorizationToken"]
    resources = ["*"] # no resource-level permissions for this action
  }

  statement {
    sid       = "PullImage"
    actions   = ["ecr:BatchGetImage", "ecr:GetDownloadUrlForLayer", "ecr:BatchCheckLayerAvailability"]
    resources = [each.value.repo]
  }

  statement {
    sid       = "WriteLogs"
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = [for arn in each.value.logs : "${arn}:*"]
  }

  statement {
    sid       = "InjectSecrets"
    actions   = ["secretsmanager:GetSecretValue"]
    resources = each.value.secrets
  }
}

resource "aws_iam_role_policy" "execution" {
  for_each = var.installed ? local.execution : {}
  name     = "${each.key}-execution"
  role     = aws_iam_role.execution[each.key].id
  policy   = data.aws_iam_policy_document.execution[each.key].json
}

# The containers' own permissions: CSV exports in the lake (exports/ prefix) and nothing else.
resource "aws_iam_role" "task" {
  for_each           = toset(["api", "worker"])
  name               = "${var.name_prefix}-${each.key}-task"
  description        = "The ${each.key} container: CSV exports in the lake only."
  assume_role_policy = data.aws_iam_policy_document.ecs_tasks_trust.json
}

data "aws_iam_policy_document" "task" {
  for_each = toset(["api", "worker"])

  statement {
    sid       = "Exports"
    actions   = each.key == "worker" ? ["s3:PutObject", "s3:GetObject"] : ["s3:GetObject"]
    resources = ["${var.lake_bucket_arn}/exports/*"]
  }
}

resource "aws_iam_role_policy" "task" {
  for_each = toset(["api", "worker"])
  name     = "${each.key}-exports"
  role     = aws_iam_role.task[each.key].id
  policy   = data.aws_iam_policy_document.task[each.key].json
}

# ---------------------------------------------------------------------------
# Cloud Map (gated)
# ---------------------------------------------------------------------------
resource "aws_service_discovery_private_dns_namespace" "this" {
  count       = var.enabled ? 1 : 0
  name        = "${var.name_prefix}.internal"
  description = "Service discovery for the API (API Gateway VPC Link target)"
  vpc         = var.vpc_id
}

resource "aws_service_discovery_service" "api" {
  count = var.enabled ? 1 : 0
  name  = "api"

  dns_config {
    namespace_id   = aws_service_discovery_private_dns_namespace.this[0].id
    routing_policy = "MULTIVALUE"

    dns_records {
      ttl  = 10
      type = "SRV"
    }
  }

  # No health_check_custom_config: AWS does not store an empty one, so declaring it made every plan
  # replace the service (and with it the ECS registration and the API Gateway integration).
  # Cloud Map returns every registered task; ECS deregisters a task when it stops.
}

# ---------------------------------------------------------------------------
# Task definitions (gated)
# ---------------------------------------------------------------------------
locals {
  log_config = {
    for k, g in local.log_groups : k => {
      logDriver = "awslogs"
      options = {
        awslogs-group         = g
        awslogs-region        = local.region
        awslogs-stream-prefix = k
        mode                  = "non-blocking"
        max-buffer-size       = "4m"
      }
    }
  }
}

resource "aws_ecs_task_definition" "api" {
  count = var.enabled ? 1 : 0

  family                   = "${var.name_prefix}-api"
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = var.api_cpu
  memory                   = var.api_memory
  execution_role_arn       = aws_iam_role.execution["api"].arn
  task_role_arn            = aws_iam_role.task["api"].arn

  runtime_platform {
    operating_system_family = "LINUX"
    cpu_architecture        = "ARM64"
  }

  container_definitions = jsonencode([
    {
      name         = "api"
      image        = local.api_image
      essential    = true
      portMappings = [{ containerPort = 8000, protocol = "tcp" }]
      environment = concat(local.common_env, local.postgres_env, [
        { name = "POSTGRES_USER", value = "mpr_app" },
        { name = "JWT_EXPIRES_MINUTES", value = "60" },
        { name = "API_DOCS", value = "false" },
      ])
      secrets = [
        { name = "POSTGRES_PASSWORD", valueFrom = "${local.secret_arn.db_passwords}:app::" },
        { name = "JWT_SECRET", valueFrom = "${local.secret_arn.app_config}:jwt_secret::" },
      ]
      healthCheck = {
        command     = ["CMD-SHELL", "python -c \"import urllib.request; urllib.request.urlopen('http://localhost:8000/healthz', timeout=2)\""]
        interval    = 15
        timeout     = 5
        retries     = 3
        startPeriod = 30
      }
      logConfiguration = local.log_config["api"]
      stopTimeout      = 30
    }
  ])
}

resource "aws_ecs_task_definition" "worker" {
  count = var.enabled ? 1 : 0

  family                   = "${var.name_prefix}-worker"
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = var.worker_cpu
  memory                   = var.worker_memory
  execution_role_arn       = aws_iam_role.execution["worker"].arn
  task_role_arn            = aws_iam_role.task["worker"].arn

  runtime_platform {
    operating_system_family = "LINUX"
    cpu_architecture        = "ARM64"
  }

  container_definitions = jsonencode([
    {
      name      = "worker"
      image     = local.worker_image
      essential = true
      environment = concat(local.common_env, local.postgres_env, [
        { name = "POSTGRES_USER", value = "mpr_app" },
        { name = "LLM_MODEL", value = var.llm_model },
        { name = "LLM_EFFORT", value = "medium" },
        { name = "SNOWFLAKE_ACCOUNT", value = var.snowflake_account },
        { name = "SNOWFLAKE_DATABASE", value = "MPR" },
      ])
      secrets = [
        { name = "POSTGRES_PASSWORD", valueFrom = "${local.secret_arn.db_passwords}:app::" },
        { name = "ANTHROPIC_API_KEY", valueFrom = local.secret_arn.anthropic },
        { name = "SNOWFLAKE_AGENT_PRIVATE_KEY", valueFrom = var.snowflake_agent_key_secret_arn },
      ]
      logConfiguration = local.log_config["worker"]
      stopTimeout      = 120 # SIGTERM finishes the current job first
    }
  ])
}

# One-off tasks (make app-bootstrap / app-user): `mpr_api.cli bootstrap-db` as the RDS master user,
# and `create-user` for the demo account. The command is given at run time.
resource "aws_ecs_task_definition" "bootstrap" {
  count = var.enabled ? 1 : 0

  family                   = "${var.name_prefix}-bootstrap"
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = 256
  memory                   = 512
  execution_role_arn       = aws_iam_role.execution["bootstrap"].arn

  runtime_platform {
    operating_system_family = "LINUX"
    cpu_architecture        = "ARM64"
  }

  container_definitions = jsonencode([
    {
      name        = "bootstrap"
      image       = local.api_image
      essential   = true
      command     = ["python", "-m", "mpr_api.cli", "bootstrap-db"]
      environment = concat(local.common_env, local.postgres_env, [{ name = "POSTGRES_USER", value = "mpr_app" }])
      secrets = [
        { name = "MASTER_DB_USER", valueFrom = "${var.db_master_secret_arn}:username::" },
        { name = "MASTER_DB_PASSWORD", valueFrom = "${var.db_master_secret_arn}:password::" },
        { name = "APP_DB_PASSWORD", valueFrom = "${local.secret_arn.db_passwords}:app::" },
        { name = "LOADER_DB_PASSWORD", valueFrom = "${local.secret_arn.db_passwords}:loader::" },
        { name = "POSTGRES_PASSWORD", valueFrom = "${local.secret_arn.db_passwords}:app::" },
        { name = "JWT_SECRET", valueFrom = "${local.secret_arn.app_config}:jwt_secret::" },
        { name = "MPR_USER_PASSWORD", valueFrom = "${local.secret_arn.app_config}:demo_user_password::" },
      ]
      logConfiguration = local.log_config["bootstrap"]
    }
  ])
}

# ---------------------------------------------------------------------------
# Services (gated)
# ---------------------------------------------------------------------------
resource "aws_ecs_service" "api" {
  count = var.enabled ? 1 : 0

  name             = "api"
  cluster          = var.cluster_arn
  task_definition  = aws_ecs_task_definition.api[0].arn
  desired_count    = 1
  launch_type      = "FARGATE"
  platform_version = "LATEST"
  propagate_tags   = "SERVICE"

  network_configuration {
    subnets          = var.public_subnet_ids
    security_groups  = [var.security_group_ids["api"]]
    assign_public_ip = true # no NAT: ECR, Secrets Manager and logs are reached directly
  }

  service_registries {
    registry_arn   = aws_service_discovery_service.api[0].arn
    container_name = "api"
    container_port = 8000
  }

  deployment_circuit_breaker {
    enable   = true
    rollback = true
  }
}

resource "aws_ecs_service" "worker" {
  count = var.enabled ? 1 : 0

  name             = "worker"
  cluster          = var.cluster_arn
  task_definition  = aws_ecs_task_definition.worker[0].arn
  desired_count    = 1
  launch_type      = var.worker_use_spot ? null : "FARGATE"
  platform_version = "LATEST"
  propagate_tags   = "SERVICE"

  dynamic "capacity_provider_strategy" {
    for_each = var.worker_use_spot ? [1] : []
    content {
      capacity_provider = "FARGATE_SPOT"
      weight            = 1
    }
  }

  network_configuration {
    subnets          = var.public_subnet_ids
    security_groups  = [var.security_group_ids["worker"]]
    assign_public_ip = true
  }

  deployment_circuit_breaker {
    enable   = true
    rollback = true
  }
}

# ---------------------------------------------------------------------------
# API Gateway HTTP API (gated)
# ---------------------------------------------------------------------------
resource "aws_apigatewayv2_vpc_link" "this" {
  count              = var.enabled ? 1 : 0
  name               = "${var.name_prefix}-api"
  subnet_ids         = var.public_subnet_ids
  security_group_ids = [var.security_group_ids["vpc_link"]]
}

resource "aws_apigatewayv2_api" "this" {
  count         = var.enabled ? 1 : 0
  name          = "${var.name_prefix}-api"
  protocol_type = "HTTP"
  description   = "Medicare Provider Risk API (behind CloudFront at /api/*)"
}

resource "aws_apigatewayv2_integration" "api" {
  count                  = var.enabled ? 1 : 0
  api_id                 = aws_apigatewayv2_api.this[0].id
  integration_type       = "HTTP_PROXY"
  integration_method     = "ANY"
  integration_uri        = aws_service_discovery_service.api[0].arn
  connection_type        = "VPC_LINK"
  connection_id          = aws_apigatewayv2_vpc_link.this[0].id
  payload_format_version = "1.0"
  timeout_milliseconds   = 29000
}

resource "aws_apigatewayv2_route" "api" {
  for_each  = var.enabled ? toset(["ANY /api/{proxy+}", "POST /api/auth/login"]) : toset([])
  api_id    = aws_apigatewayv2_api.this[0].id
  route_key = each.key
  target    = "integrations/${aws_apigatewayv2_integration.api[0].id}"
}

resource "aws_cloudwatch_log_group" "api_access" {
  count             = var.enabled ? 1 : 0
  name              = "/aws/apigateway/${var.name_prefix}-api"
  retention_in_days = var.log_retention_days
}

resource "aws_apigatewayv2_stage" "default" {
  count       = var.enabled ? 1 : 0
  api_id      = aws_apigatewayv2_api.this[0].id
  name        = "$default"
  auto_deploy = true

  default_route_settings {
    throttling_burst_limit = 100
    throttling_rate_limit  = 50
  }

  # sign-in: a much tighter limit, against password guessing (on top of argon2's cost)
  route_settings {
    route_key              = "POST /api/auth/login"
    throttling_burst_limit = 10
    throttling_rate_limit  = 2
  }

  access_log_settings {
    destination_arn = aws_cloudwatch_log_group.api_access[0].arn
    # no query strings (they can hold search terms) and no request bodies
    format = jsonencode({
      request  = "$context.requestId" # API Gateway requires a request id in the format
      time     = "$context.requestTime"
      method   = "$context.httpMethod"
      route    = "$context.routeKey"
      path     = "$context.path"
      status   = "$context.status"
      latency  = "$context.responseLatency"
      upstream = "$context.integration.status"
      error    = "$context.integrationErrorMessage"
    })
  }

  depends_on = [aws_apigatewayv2_route.api]
}
