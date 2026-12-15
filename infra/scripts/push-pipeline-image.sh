#!/usr/bin/env bash
# Push a local pipeline image to ECR (mpr-<env>/pipeline:<tag>). Tags are immutable in ECR, so
# each commit gets its own tag and an image can't be replaced under a running task definition.
#
# Usage: infra/scripts/push-pipeline-image.sh <local-image> <tag>
set -euo pipefail

local_image="${1:?usage: $0 <local-image> <tag>}"
tag="${2:?usage: $0 <local-image> <tag>}"
cd "$(dirname "$0")/../.."

profile="${TF_AWS_PROFILE:-mpr}"
region="${AWS_REGION:-us-east-2}"
env_dir="infra/terraform/environments/${TF_ENV:-dev}"

repo="$(AWS_PROFILE="$profile" terraform -chdir="$env_dir" output -json ecr_repository_urls \
  | python3 -c 'import json, sys; print(json.load(sys.stdin)["pipeline"])')"
registry="${repo%%/*}"

aws ecr get-login-password --profile "$profile" --region "$region" \
  | docker login --username AWS --password-stdin "$registry"
docker tag "$local_image" "$repo:$tag"
docker push "$repo:$tag"
echo "pushed $repo:$tag"
