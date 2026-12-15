variable "region" {
  description = "AWS region. Must match the Snowflake account region (AWS_US_EAST_2)."
  type        = string
  default     = "us-east-2"
}

variable "project" {
  description = "Short project prefix used in resource names."
  type        = string
  default     = "mpr"
}
