variable "name_prefix" {
  description = "Prefix for resource names, e.g. mpr-dev."
  type        = string
}

variable "snowflake_storage_aws_iam_user_arn" {
  description = "STORAGE_AWS_IAM_USER_ARN from DESC INTEGRATION MPR_S3_INT. Empty until the handshake (M1)."
  type        = string
  default     = ""
}

variable "snowflake_storage_external_id" {
  description = "STORAGE_AWS_EXTERNAL_ID from DESC INTEGRATION MPR_S3_INT. Empty until the handshake (M1)."
  type        = string
  default     = ""
}

variable "ecr_repositories" {
  description = "ECR repositories to create, one per container image."
  type        = list(string)
  default     = ["pipeline", "api", "worker"]
}

variable "ecr_keep_images" {
  description = "Number of most recent images kept per ECR repository."
  type        = number
  default     = 5
}
