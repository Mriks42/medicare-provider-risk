# M5: the pipeline as an ECS Fargate task, started monthly by EventBridge.
#
# Nothing here is billed while idle. A run costs Fargate time (ARM64, 2 vCPU / 12 GB by default:
# about $0.11 per hour) plus a public IPv4 address for the task's lifetime ($0.005 per hour).
#
#   - ECS cluster (no Container Insights: it is billed per metric)
#   - CloudWatch log group, 30-day retention
#   - Task execution role: pull this one image, write this one log group, read the Snowflake key
#     secret (injected as the env var SNOWFLAKE_PIPELINE_PRIVATE_KEY; never in the image,
#     the task definition or Terraform state)
#   - Task role: the M1 lake policy (raw/, serving/, mlflow/; no delete on raw/). Nothing else:
#     Snowflake access is the key pair, not AWS.
#   - Task definition (only when an image tag is given): runs `python -m mpr_pipeline.run monthly_job`
#   - EventBridge rule (cron) -> ecs:RunTask in a public subnet with a public IP, no NAT
#   - Failure alerts to the monitoring SNS topic: the task stopped with a non-zero exit code or
#     failed to start, or EventBridge could not start it at all.

data "aws_region" "current" {}

locals {
  region       = data.aws_region.current.region
  task_enabled = var.image_tag != ""
  family       = "${var.name_prefix}-pipeline"
  log_group    = "/ecs/${var.name_prefix}/pipeline"
}

resource "aws_ecs_cluster" "this" {
  name = var.name_prefix

  setting {
    name  = "containerInsights"
    value = "disabled"
  }
}

# Lets the app's worker run on FARGATE_SPOT if that option is turned on (M8). No default strategy:
# the pipeline task and the API keep using plain FARGATE.
resource "aws_ecs_cluster_capacity_providers" "this" {
  cluster_name       = aws_ecs_cluster.this.name
  capacity_providers = ["FARGATE", "FARGATE_SPOT"]
}

resource "aws_cloudwatch_log_group" "pipeline" {
  name              = local.log_group
  retention_in_days = var.log_retention_days
}

# ---------------------------------------------------------------------------
# Roles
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

resource "aws_iam_role" "task_execution" {
  name               = "${var.name_prefix}-pipeline-execution"
  description        = "ECS agent for the pipeline task: pull the image, write logs, inject the Snowflake key."
  assume_role_policy = data.aws_iam_policy_document.ecs_tasks_trust.json
}

data "aws_iam_policy_document" "task_execution" {
  statement {
    sid       = "EcrAuth"
    actions   = ["ecr:GetAuthorizationToken"]
    resources = ["*"] # this action has no resource-level permissions
  }

  statement {
    sid       = "PullPipelineImage"
    actions   = ["ecr:BatchGetImage", "ecr:GetDownloadUrlForLayer", "ecr:BatchCheckLayerAvailability"]
    resources = [var.ecr_repository_arn]
  }

  statement {
    sid       = "WriteLogs"
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["${aws_cloudwatch_log_group.pipeline.arn}:*"]
  }

  statement {
    sid       = "SnowflakeKey"
    actions   = ["secretsmanager:GetSecretValue"]
    resources = compact([aws_secretsmanager_secret.snowflake_pipeline_key.arn, var.db_passwords_secret_arn])
  }
}

resource "aws_iam_role_policy" "task_execution" {
  name   = "pipeline-execution"
  role   = aws_iam_role.task_execution.id
  policy = data.aws_iam_policy_document.task_execution.json
}

resource "aws_iam_role" "task" {
  name               = "${var.name_prefix}-pipeline-task"
  description        = "The pipeline container itself: lake access only (raw/, serving/, mlflow/; no delete on raw/)."
  assume_role_policy = data.aws_iam_policy_document.ecs_tasks_trust.json
}

resource "aws_iam_role_policy_attachment" "task_lake" {
  role       = aws_iam_role.task.name
  policy_arn = aws_iam_policy.pipeline_lake.arn
}

# ---------------------------------------------------------------------------
# Task definition
# ---------------------------------------------------------------------------
resource "aws_ecs_task_definition" "pipeline" {
  count = local.task_enabled ? 1 : 0

  family                   = local.family
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = var.task_cpu
  memory                   = var.task_memory
  execution_role_arn       = aws_iam_role.task_execution.arn
  task_role_arn            = aws_iam_role.task.arn

  runtime_platform {
    operating_system_family = "LINUX"
    cpu_architecture        = "ARM64"
  }

  container_definitions = jsonencode([
    {
      name      = "pipeline"
      image     = "${var.ecr_repository_url}:${var.image_tag}"
      essential = true
      command   = ["monthly_job"]
      environment = concat([
        { name = "ENV", value = "aws" },
        { name = "AWS_REGION", value = local.region },
        { name = "AWS_DEFAULT_REGION", value = local.region },
        { name = "STORAGE_BACKEND", value = "s3" },
        { name = "LAKE_BUCKET", value = var.lake_bucket_name },
        { name = "SNOWFLAKE_ACCOUNT", value = var.snowflake_account },
        { name = "SNOWFLAKE_DATABASE", value = "MPR" },
        { name = "SNOWFLAKE_PIPELINE_USER", value = "MPR_PIPELINE_SVC" },
        { name = "SNOWFLAKE_PIPELINE_ROLE", value = "PIPELINE_ROLE" },
        { name = "SNOWFLAKE_PIPELINE_WAREHOUSE", value = "MPR_PIPELINE_WH" },
        { name = "HTTP_USER_AGENT", value = "medicare-provider-risk/0.1" },
        ], var.postgres_host == "" ? [] : [
        # M8: while the app is up, the export is also loaded into RDS as the mpr_loader role
        { name = "POSTGRES_HOST", value = var.postgres_host },
        { name = "POSTGRES_PORT", value = "5432" },
        { name = "POSTGRES_DB", value = "mpr" },
        { name = "POSTGRES_USER", value = "mpr_loader" },
        { name = "POSTGRES_SSLMODE", value = "require" },
      ])
      secrets = concat([
        { name = "SNOWFLAKE_PIPELINE_PRIVATE_KEY", valueFrom = aws_secretsmanager_secret.snowflake_pipeline_key.arn },
        ], var.postgres_host == "" ? [] : [
        { name = "POSTGRES_PASSWORD", valueFrom = "${var.db_passwords_secret_arn}:loader::" },
      ])
      logConfiguration = {
        logDriver = "awslogs"
        options = {
          awslogs-group         = aws_cloudwatch_log_group.pipeline.name
          awslogs-region        = local.region
          awslogs-stream-prefix = "pipeline"
          # ECS defaults to non-blocking with a 1 MB buffer; the first AWS run lost a burst of
          # lines at the end of the export. A larger buffer keeps them without ever blocking.
          mode            = "non-blocking"
          max-buffer-size = "25m"
        }
      }
      linuxParameters = { initProcessEnabled = true }
      stopTimeout     = 120
    }
  ])
}

# ---------------------------------------------------------------------------
# Monthly schedule: EventBridge rule -> ecs:RunTask
# ---------------------------------------------------------------------------
data "aws_iam_policy_document" "events_trust" {
  statement {
    actions = ["sts:AssumeRole"]

    principals {
      type        = "Service"
      identifiers = ["events.amazonaws.com"]
    }

    condition {
      test     = "StringEquals"
      variable = "aws:SourceAccount"
      values   = [local.account_id]
    }
  }
}

resource "aws_iam_role" "events" {
  name               = "${var.name_prefix}-pipeline-schedule"
  description        = "EventBridge: start the pipeline task, nothing else."
  assume_role_policy = data.aws_iam_policy_document.events_trust.json
}

data "aws_iam_policy_document" "events" {
  statement {
    sid       = "RunPipelineTask"
    actions   = ["ecs:RunTask"]
    resources = ["arn:${local.partition}:ecs:${local.region}:${local.account_id}:task-definition/${local.family}:*"]

    condition {
      test     = "ArnEquals"
      variable = "ecs:cluster"
      values   = [aws_ecs_cluster.this.arn]
    }
  }

  statement {
    sid       = "PassTaskRoles"
    actions   = ["iam:PassRole"]
    resources = [aws_iam_role.task_execution.arn, aws_iam_role.task.arn]

    condition {
      test     = "StringEquals"
      variable = "iam:PassedToService"
      values   = ["ecs-tasks.amazonaws.com"]
    }
  }
}

resource "aws_iam_role_policy" "events" {
  name   = "run-pipeline-task"
  role   = aws_iam_role.events.id
  policy = data.aws_iam_policy_document.events.json
}

resource "aws_cloudwatch_event_rule" "monthly" {
  count = local.task_enabled ? 1 : 0

  name                = "${local.family}-monthly"
  description         = "Monthly pipeline run, after OIG posts the LEIE file (around the 10th)"
  schedule_expression = var.schedule_expression
  state               = var.schedule_enabled ? "ENABLED" : "DISABLED"
}

resource "aws_cloudwatch_event_target" "monthly" {
  count = local.task_enabled ? 1 : 0

  rule      = aws_cloudwatch_event_rule.monthly[0].name
  target_id = "pipeline-task"
  arn       = aws_ecs_cluster.this.arn
  role_arn  = aws_iam_role.events.arn

  ecs_target {
    task_definition_arn = aws_ecs_task_definition.pipeline[0].arn
    task_count          = 1
    launch_type         = "FARGATE"
    platform_version    = "LATEST"
    propagate_tags      = "TASK_DEFINITION"

    network_configuration {
      subnets          = var.subnet_ids
      security_groups  = [var.security_group_id]
      assign_public_ip = true
    }
  }

  retry_policy {
    maximum_event_age_in_seconds = 3600
    maximum_retry_attempts       = 2
  }
}

# ---------------------------------------------------------------------------
# Failure alerts -> SNS (email)
# ---------------------------------------------------------------------------
resource "aws_cloudwatch_event_rule" "task_failed" {
  count = var.alerts_enabled ? 1 : 0

  name        = "${local.family}-failed"
  description = "The pipeline task stopped with a non-zero exit code, or failed to start"
  event_pattern = jsonencode({
    source        = ["aws.ecs"]
    "detail-type" = ["ECS Task State Change"]
    detail = {
      clusterArn = [aws_ecs_cluster.this.arn]
      group      = ["family:${local.family}"]
      lastStatus = ["STOPPED"]
      "$or" = [
        { containers = { exitCode = [{ "anything-but" = 0 }] } },
        { stopCode = ["TaskFailedToStart"] },
      ]
    }
  })
}

resource "aws_cloudwatch_event_target" "task_failed" {
  count = var.alerts_enabled ? 1 : 0

  rule      = aws_cloudwatch_event_rule.task_failed[0].name
  target_id = "alerts-topic"
  arn       = var.alerts_topic_arn

  input_transformer {
    input_paths = {
      task   = "$.detail.taskArn"
      stop   = "$.detail.stopCode"
      reason = "$.detail.stoppedReason"
    }
    input_template = "\"The Medicare Provider Risk pipeline task failed. Stop code: <stop>. Reason: <reason>. Task: <task>. Logs: CloudWatch log group ${local.log_group}; run history: MPR.OPS.PIPELINE_RUNS.\""
  }
}

resource "aws_cloudwatch_metric_alarm" "schedule_failed" {
  count = local.task_enabled && var.alerts_enabled ? 1 : 0

  alarm_name          = "${local.family}-schedule-failed"
  alarm_description   = "EventBridge could not start the monthly pipeline task (after its retries)."
  namespace           = "AWS/Events"
  metric_name         = "FailedInvocations"
  dimensions          = { RuleName = aws_cloudwatch_event_rule.monthly[0].name }
  statistic           = "Sum"
  period              = 300
  evaluation_periods  = 1
  threshold           = 0
  comparison_operator = "GreaterThanThreshold"
  treat_missing_data  = "notBreaching"
  alarm_actions       = [var.alerts_topic_arn]
}
