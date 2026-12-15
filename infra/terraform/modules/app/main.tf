# Module: app                                             (resources arrive in M8)
#
# App Runner replacement: App Runner is closed to new AWS customers and isn't on
# the Free plan. The API runs as an ECS Fargate service behind an API Gateway
# HTTP API, with no load balancer and no NAT.
#
# Planned resources:
#   always on (free or near-free, kept through app-down):
#   - Secrets Manager containers: <name_prefix>/app/jwt-secret, <name_prefix>/app/anthropic-api-key
#   - IAM: API task role (read app secrets; no S3, no Snowflake),
#          worker task role (read app secrets + Snowflake agent key),
#          shared task execution role, CloudWatch log groups (30 days)
#   gated by var.enabled (app-down removes them):
#   - Cloud Map private DNS namespace + service (SRV records)
#   - ECS service "api":    ARM64 Fargate, api_cpu/api_memory, public subnet + public IP,
#                           registered in Cloud Map, min 1 task
#   - ECS service "worker": ARM64 Fargate (FARGATE_SPOT when worker_use_spot is true),
#                           worker_cpu/worker_memory, 1 task
#   - API Gateway HTTP API + VPC Link + HTTP_PROXY integration to the Cloud Map service,
#     route ANY /api/{proxy+}, default stage with access logs and throttling

terraform {
  required_providers {
    aws = {
      source = "hashicorp/aws"
    }
  }
}
