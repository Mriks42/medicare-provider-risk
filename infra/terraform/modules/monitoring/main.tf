# Module: monitoring                         (budget in M1; alarms in M5 and M8)
#
# Planned resources:
#   M1
#   - AWS Budgets monthly cost budget of budget_limit_usd, measured WITHOUT credits so
#     it shows real spend. Email alerts at 50%, 80% and 100% of actual spend and
#     100% of forecast, sent to budget_alert_email.
#   M5
#   - SNS topic + email subscription for alarms
#   - Pipeline task failure: EventBridge rule on ECS task STOPPED with a non-zero
#     exit code -> SNS
#   M8
#   - Worker errors: CloudWatch Logs metric filter on ERROR lines -> alarm -> SNS
#   - API 5xx: API Gateway 5xx metric alarm -> SNS

terraform {
  required_providers {
    aws = {
      source = "hashicorp/aws"
    }
  }
}
