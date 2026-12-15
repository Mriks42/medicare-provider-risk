# Module: storage                                         (resources arrive in M1)
#
# Planned resources:
#   - Lake bucket  <name_prefix>-lake-<account_id>
#       raw/<source>/<release>/...   permanent archive (Parquet; LEIE CSV originals too)
#       serving/<run_id>/<table>/    Snowflake unloads, loaded into Postgres
#       mlflow/                      MLflow artifacts
#     Versioning, SSE-S3, public access blocked, TLS-only bucket policy,
#     deny DeleteObject on raw/* (the archive is permanent),
#     expiry of noncurrent versions after 90 days.
#   - ECR repositories: pipeline, api, worker
#     (scan on push, immutable tags, lifecycle keeps the last N images).
#     They live here, not in the app module, so app-down never deletes images.
#   - IAM role <name_prefix>-snowflake-s3, assumed by Snowflake's storage integration.
#       Permissions: s3:ListBucket on raw/ and serving/, s3:GetObject(+Version) on raw/*
#       and serving/*, s3:PutObject and s3:DeleteObject on serving/* only.
#       Trust: before the handshake (both snowflake_* variables empty), the role
#       trusts only this account's root, with an impossible external ID.
#       After the handshake, it trusts only the Snowflake IAM user ARN with
#       sts:ExternalId = snowflake_storage_external_id.

terraform {
  required_providers {
    aws = {
      source = "hashicorp/aws"
    }
  }
}
