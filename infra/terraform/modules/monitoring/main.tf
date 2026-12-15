# Module: monitoring (budget in M1; alarms in M5 and M8)
#
#   M1
#   - AWS Budgets monthly cost budget, measured WITHOUT credits so it shows real
#     usage. Email at 50%, 80% and 100% of actual spend and 100% of forecast.
#   M5
#   - SNS topic + email subscription for alarms; pipeline task failure -> SNS
#   M8
#   - Worker errors (log metric filter) and API 5xx (API Gateway) alarms -> SNS

terraform {
  required_providers {
    aws = {
      source = "hashicorp/aws"
    }
  }
}

locals {
  alerts = [
    { type = "ACTUAL", threshold = 50 },
    { type = "ACTUAL", threshold = 80 },
    { type = "ACTUAL", threshold = 100 },
    { type = "FORECASTED", threshold = 100 },
  ]
}

resource "aws_budgets_budget" "monthly" {
  name         = "${var.name_prefix}-monthly"
  budget_type  = "COST"
  limit_amount = format("%.2f", var.budget_limit_usd)
  limit_unit   = "USD"
  time_unit    = "MONTHLY"

  cost_types {
    include_credit = false
    include_refund = false
  }

  dynamic "notification" {
    for_each = local.alerts

    content {
      comparison_operator        = "GREATER_THAN"
      threshold                  = notification.value.threshold
      threshold_type             = "PERCENTAGE"
      notification_type          = notification.value.type
      subscriber_email_addresses = [var.budget_alert_email]
    }
  }
}
