output "budget_name" {
  description = "Name of the monthly AWS budget."
  value       = aws_budgets_budget.monthly.name
}

output "alerts_topic_arn" {
  description = "SNS topic for pipeline (and, in M8, app) alerts."
  value       = aws_sns_topic.alerts.arn
}
