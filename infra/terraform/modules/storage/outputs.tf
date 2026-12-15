output "lake_bucket_name" {
  description = "Name of the data lake bucket (LAKE_BUCKET in .env)."
  value       = aws_s3_bucket.lake.bucket
}

output "lake_bucket_arn" {
  description = "ARN of the data lake bucket."
  value       = aws_s3_bucket.lake.arn
}

output "snowflake_s3_role_arn" {
  description = "IAM role ARN for STORAGE_AWS_ROLE_ARN in the Snowflake storage integration."
  value       = aws_iam_role.snowflake.arn
}

output "snowflake_handshake_done" {
  description = "Whether the role trusts the Snowflake IAM user yet."
  value       = local.handshake_done
}

output "ecr_repository_urls" {
  description = "ECR repository URLs by short name."
  value       = { for k, r in aws_ecr_repository.this : k => r.repository_url }
}

output "ecr_repository_arns" {
  description = "ECR repository ARNs by short name (for least-privilege pull policies)."
  value       = { for k, r in aws_ecr_repository.this : k => r.arn }
}
