# Module: data-pipeline (secrets and IAM in M1; the ECS task and schedule in M5)
#
#   M1
#   - Secrets Manager secrets. Terraform creates only the containers: values are set
#     with the AWS CLI, so private keys never enter Terraform state.
#   - Managed policy <name_prefix>-pipeline-lake: lake read/write for raw/, serving/
#     and mlflow/, with no delete on raw/. The M5 task role reuses it.
#   - IAM role <name_prefix>-pipeline-local, assumable only by principals in this
#     account, so laptop runs in M1-M4 are least-privilege too (AWS profile
#     "mpr-pipeline" with role_arn + source_profile = mpr).
#   M5 (task.tf)
#   - ECS cluster, log group, task execution role, task role, ARM64 task definition,
#     EventBridge rule -> ecs:RunTask in a public subnet with a public IP,
#     task-failure rule and schedule-failure alarm -> monitoring SNS.

terraform {
  required_providers {
    aws = {
      source = "hashicorp/aws"
    }
  }
}

data "aws_caller_identity" "current" {}
data "aws_partition" "current" {}

locals {
  account_id = data.aws_caller_identity.current.account_id
  partition  = data.aws_partition.current.partition
  lake_arn   = var.lake_bucket_arn
}

# ---------------------------------------------------------------------------
# Secrets (containers only)
# ---------------------------------------------------------------------------
resource "aws_secretsmanager_secret" "snowflake_pipeline_key" {
  name                    = "${var.name_prefix}/snowflake/pipeline-private-key"
  description             = "PKCS#8 private key of Snowflake user MPR_PIPELINE_SVC. Value set with the AWS CLI."
  recovery_window_in_days = 7
}

resource "aws_secretsmanager_secret" "snowflake_agent_key" {
  name                    = "${var.name_prefix}/snowflake/agent-private-key"
  description             = "PKCS#8 private key of Snowflake user MPR_AGENT_SVC. Value set with the AWS CLI."
  recovery_window_in_days = 7
}

# ---------------------------------------------------------------------------
# Lake access for the pipeline
# ---------------------------------------------------------------------------
data "aws_iam_policy_document" "pipeline_lake" {
  statement {
    sid       = "BucketLocation"
    actions   = ["s3:GetBucketLocation"]
    resources = [local.lake_arn]
  }

  statement {
    sid       = "ListLakePrefixes"
    actions   = ["s3:ListBucket", "s3:ListBucketMultipartUploads"]
    resources = [local.lake_arn]

    condition {
      test     = "StringLike"
      variable = "s3:prefix"
      values   = ["raw/*", "serving/*", "mlflow/*"]
    }
  }

  statement {
    sid = "ReadWriteLake"
    actions = [
      "s3:GetObject",
      "s3:PutObject",
      "s3:AbortMultipartUpload",
      "s3:ListMultipartUploadParts",
    ]
    resources = [
      "${local.lake_arn}/raw/*",
      "${local.lake_arn}/serving/*",
      "${local.lake_arn}/mlflow/*",
    ]
  }

  statement {
    sid       = "DeleteOutsideRaw"
    actions   = ["s3:DeleteObject"]
    resources = ["${local.lake_arn}/serving/*", "${local.lake_arn}/mlflow/*"]
  }
}

resource "aws_iam_policy" "pipeline_lake" {
  name        = "${var.name_prefix}-pipeline-lake"
  description = "Pipeline access to the lake: read/write raw/, serving/, mlflow/; no delete on raw/."
  policy      = data.aws_iam_policy_document.pipeline_lake.json
}

# ---------------------------------------------------------------------------
# Laptop role for M1-M4 runs (least privilege instead of full access)
# ---------------------------------------------------------------------------
data "aws_iam_policy_document" "pipeline_local_trust" {
  statement {
    actions = ["sts:AssumeRole", "sts:SetSourceIdentity", "sts:TagSession"]

    principals {
      type        = "AWS"
      identifiers = ["arn:${local.partition}:iam::${local.account_id}:root"]
    }
  }
}

resource "aws_iam_role" "pipeline_local" {
  name                 = "${var.name_prefix}-pipeline-local"
  description          = "Assumed from the developer laptop to run the pipeline with pipeline-only permissions."
  assume_role_policy   = data.aws_iam_policy_document.pipeline_local_trust.json
  max_session_duration = 43200
}

resource "aws_iam_role_policy_attachment" "pipeline_local_lake" {
  role       = aws_iam_role.pipeline_local.name
  policy_arn = aws_iam_policy.pipeline_lake.arn
}
