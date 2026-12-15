terraform {
  required_version = ">= 1.11.0"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.0"
    }
  }

  # Partial configuration. `make tf-bootstrap` writes backend.hcl (git-ignored)
  # with the bucket, key, region, use_lockfile = true and encrypt = true.
  # `make tf-init` passes it with -backend-config=backend.hcl.
  backend "s3" {}
}
