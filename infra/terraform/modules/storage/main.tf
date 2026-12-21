# Module: storage (M1)
#
#   - Lake bucket <name_prefix>-lake-<account_id>
#       raw/<source>/...       permanent archive (Parquet, plus LEIE CSV originals)
#       serving/<run>/<table>/ Snowflake unloads, loaded into Postgres
#       mlflow/                MLflow artifacts
#     Versioned, SSE-S3, public access blocked, TLS only. Nothing here can delete
#     raw/: the pipeline role has no delete permission there, and versioning keeps
#     overwritten objects for 90 days.
#   - ECR repositories pipeline, api, worker (immutable tags, scan on push, keep last N).
#     They live here, not in the app module, so app-down never deletes images.
#   - IAM role <name_prefix>-snowflake-s3, assumed by Snowflake's storage integration:
#     read raw/ and serving/, write serving/ only. Until the handshake values are set,
#     it trusts nobody useful (this account's root with an impossible external ID).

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
  account_id       = data.aws_caller_identity.current.account_id
  partition        = data.aws_partition.current.partition
  lake_bucket_name = "${var.name_prefix}-lake-${local.account_id}"
  handshake_done   = var.snowflake_storage_aws_iam_user_arn != "" && var.snowflake_storage_external_id != ""
}

# ---------------------------------------------------------------------------
# Lake bucket
# ---------------------------------------------------------------------------
resource "aws_s3_bucket" "lake" {
  bucket = local.lake_bucket_name
}

resource "aws_s3_bucket_ownership_controls" "lake" {
  bucket = aws_s3_bucket.lake.id

  rule {
    object_ownership = "BucketOwnerEnforced"
  }
}

resource "aws_s3_bucket_public_access_block" "lake" {
  bucket = aws_s3_bucket.lake.id

  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_versioning" "lake" {
  bucket = aws_s3_bucket.lake.id

  versioning_configuration {
    status = "Enabled"
  }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "lake" {
  bucket = aws_s3_bucket.lake.id

  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

resource "aws_s3_bucket_lifecycle_configuration" "lake" {
  bucket = aws_s3_bucket.lake.id

  rule {
    id     = "expire-noncurrent-versions"
    status = "Enabled"

    filter {}

    noncurrent_version_expiration {
      noncurrent_days = 90
    }

    abort_incomplete_multipart_upload {
      days_after_initiation = 3
    }
  }

  rule {
    id     = "expire-old-serving-exports"
    status = "Enabled"

    filter {
      prefix = "serving/"
    }

    expiration {
      days = 180
    }
  }

  # M8: investigators' CSV work lists (written by the worker); rebuilt any time
  rule {
    id     = "expire-csv-exports"
    status = "Enabled"

    filter {
      prefix = "exports/"
    }

    expiration {
      days = 30
    }
  }
}

data "aws_iam_policy_document" "lake" {
  statement {
    sid     = "DenyInsecureTransport"
    effect  = "Deny"
    actions = ["s3:*"]
    resources = [
      aws_s3_bucket.lake.arn,
      "${aws_s3_bucket.lake.arn}/*",
    ]

    principals {
      type        = "*"
      identifiers = ["*"]
    }

    condition {
      test     = "Bool"
      variable = "aws:SecureTransport"
      values   = ["false"]
    }
  }
}

resource "aws_s3_bucket_policy" "lake" {
  bucket = aws_s3_bucket.lake.id
  policy = data.aws_iam_policy_document.lake.json

  depends_on = [aws_s3_bucket_public_access_block.lake]
}

# ---------------------------------------------------------------------------
# ECR
# ---------------------------------------------------------------------------
resource "aws_ecr_repository" "this" {
  for_each = toset(var.ecr_repositories)

  name                 = "${var.name_prefix}/${each.key}"
  image_tag_mutability = "IMMUTABLE"

  image_scanning_configuration {
    scan_on_push = true
  }

  encryption_configuration {
    encryption_type = "AES256"
  }
}

resource "aws_ecr_lifecycle_policy" "this" {
  for_each = aws_ecr_repository.this

  repository = each.value.name
  policy = jsonencode({
    rules = [{
      rulePriority = 1
      description  = "Keep the last ${var.ecr_keep_images} images"
      selection = {
        tagStatus   = "any"
        countType   = "imageCountMoreThan"
        countNumber = var.ecr_keep_images
      }
      action = { type = "expire" }
    }]
  })
}

# ---------------------------------------------------------------------------
# Snowflake storage integration role
# ---------------------------------------------------------------------------
data "aws_iam_policy_document" "snowflake_trust" {
  statement {
    sid     = "SnowflakeStorageIntegration"
    actions = ["sts:AssumeRole"]

    principals {
      type = "AWS"
      identifiers = [
        local.handshake_done
        ? var.snowflake_storage_aws_iam_user_arn
        : "arn:${local.partition}:iam::${local.account_id}:root"
      ]
    }

    condition {
      test     = "StringEquals"
      variable = "sts:ExternalId"
      values = [
        local.handshake_done ? var.snowflake_storage_external_id : "pending-snowflake-handshake"
      ]
    }
  }
}

resource "aws_iam_role" "snowflake" {
  name                 = "${var.name_prefix}-snowflake-s3"
  description          = "Assumed by the Snowflake storage integration MPR_S3_INT: read raw/, read/write serving/."
  assume_role_policy   = data.aws_iam_policy_document.snowflake_trust.json
  max_session_duration = 3600
}

data "aws_iam_policy_document" "snowflake_access" {
  statement {
    sid       = "BucketLocation"
    actions   = ["s3:GetBucketLocation"]
    resources = [aws_s3_bucket.lake.arn]
  }

  statement {
    sid       = "ListRawAndServing"
    actions   = ["s3:ListBucket"]
    resources = [aws_s3_bucket.lake.arn]

    condition {
      test     = "StringLike"
      variable = "s3:prefix"
      values   = ["raw/*", "serving/*"]
    }
  }

  statement {
    sid     = "ReadRawAndServing"
    actions = ["s3:GetObject", "s3:GetObjectVersion"]
    resources = [
      "${aws_s3_bucket.lake.arn}/raw/*",
      "${aws_s3_bucket.lake.arn}/serving/*",
    ]
  }

  statement {
    sid       = "WriteServingOnly"
    actions   = ["s3:PutObject", "s3:DeleteObject", "s3:DeleteObjectVersion"]
    resources = ["${aws_s3_bucket.lake.arn}/serving/*"]
  }
}

resource "aws_iam_role_policy" "snowflake" {
  name   = "lake-access"
  role   = aws_iam_role.snowflake.id
  policy = data.aws_iam_policy_document.snowflake_access.json
}
