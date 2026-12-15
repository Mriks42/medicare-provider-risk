# Module: data-pipeline                     (secrets and IAM in M1; the rest in M5)
#
# Planned resources:
#   M1
#   - Secrets Manager secrets (Terraform creates only the containers; values
#     are set with the AWS CLI, so secret values never enter Terraform state):
#       <name_prefix>/snowflake/pipeline-private-key
#       <name_prefix>/snowflake/agent-private-key
#   - IAM role <name_prefix>-pipeline-local, assumable only by principals in this
#     account: same permissions as the task role, so laptop runs in M1-M4 are
#     least-privilege too (AWS profile "mpr-pipeline" with role_arn + source_profile).
#   M5
#   - ECS cluster (no hourly cost), CloudWatch log group (30-day retention)
#   - Task execution role: pull from ECR, read the pipeline secrets, write logs
#   - Task role: read/write the lake bucket raw/ (no delete), serving/, mlflow/
#   - Task definition: ARM64, task_cpu / task_memory, image from ECR
#   - EventBridge rule (schedule_expression) -> ecs:RunTask in a public subnet with a
#     public IP, plus the role EventBridge uses to start the task
#   - EventBridge rule on ECS task state change (STOPPED, non-zero exit) -> monitoring SNS

terraform {
  required_providers {
    aws = {
      source = "hashicorp/aws"
    }
  }
}
