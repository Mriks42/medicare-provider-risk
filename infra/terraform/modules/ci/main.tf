# Module: ci                                              (resources arrive in M8)
#
# GitHub Actions authenticates to AWS with OIDC, so there are no long-lived AWS keys.
#
# Planned resources:
#   - IAM OIDC identity provider for token.actions.githubusercontent.com
#   - IAM role <name_prefix>-github-deploy, trusted only for
#     repo:<github_repository>:ref:refs/heads/main (deploys)
#   - IAM role <name_prefix>-github-plan, trusted for pull requests (read-only
#     terraform plan, optional)
#   - Deploy permissions: ECR push to the 3 repositories; ECS register-task-definition
#     and update-service on this project's cluster; iam:PassRole on this project's
#     task roles only; s3:PutObject/DeleteObject on the web bucket;
#     cloudfront:CreateInvalidation on the distribution
#   Created only when github_repository is set.

terraform {
  required_providers {
    aws = {
      source = "hashicorp/aws"
    }
  }
}
