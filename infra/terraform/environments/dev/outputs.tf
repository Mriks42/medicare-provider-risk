output "name_prefix" {
  description = "Prefix used for resource names in this environment."
  value       = local.name_prefix
}

# More outputs (lake bucket, Snowflake role ARN, ECR URLs, endpoints) are added
# as the modules gain resources in M1, M5 and M8. Outputs never contain secret values.
