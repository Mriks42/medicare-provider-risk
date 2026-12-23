# Module: ci (not used: blocked on this account)
#
# The plan was GitHub Actions deploying through OIDC (no long-lived AWS keys): an IAM OIDC
# provider for token.actions.githubusercontent.com, a deploy role trusted only for
# repo:<github_repository>:ref:refs/heads/main, and narrow deploy permissions (ECR push, ECS
# update-service, iam:PassRole on this project's task roles, the web bucket, a CloudFront
# invalidation). This AWS account's SCP denies creating OIDC providers, so in M8 GitHub runs CI
# only (.github/workflows/ci.yml) and deploys run from the laptop (make app-push / deploy).
# The module has no resources.

terraform {
  required_providers {
    aws = {
      source = "hashicorp/aws"
    }
  }
}
