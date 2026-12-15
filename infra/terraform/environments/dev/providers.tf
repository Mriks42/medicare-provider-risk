provider "aws" {
  region = var.region

  # Refuse to run against any other account once aws_account_id is set in tfvars.
  allowed_account_ids = var.aws_account_id == "" ? null : [var.aws_account_id]

  default_tags {
    tags = local.tags
  }
}
