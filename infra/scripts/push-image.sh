#!/usr/bin/env bash
# Push a local image to ECR as mpr-<env>/<repo>:<tag>. ECR tags are immutable: each commit gets
# its own tag, so a running task definition's image can never be replaced under it.
#
# Usage: infra/scripts/push-image.sh <local-image> <repo: api|worker|pipeline> <tag>
set -euo pipefail
local_image="${1:?usage: $0 <local-image> <repo> <tag>}"
repo_key="${2:?usage: $0 <local-image> <repo> <tag>}"
tag="${3:?usage: $0 <local-image> <repo> <tag>}"
cd "$(dirname "$0")/../.."

profile="${TF_AWS_PROFILE:-mpr}"
region="${AWS_REGION:-us-east-2}"
env_dir="infra/terraform/environments/${TF_ENV:-dev}"

repo="$(AWS_PROFILE="$profile" terraform -chdir="$env_dir" output -json ecr_repository_urls \
  | python3 -c "import json, sys; print(json.load(sys.stdin)['$repo_key'])")"
registry="${repo%%/*}"
if aws ecr describe-images --profile "$profile" --region "$region" \
     --repository-name "${repo#*/}" --image-ids imageTag="$tag" >/dev/null 2>&1; then
  echo "$repo:$tag already in ECR"
  exit 0
fi
aws ecr get-login-password --profile "$profile" --region "$region" \
  | docker login --username AWS --password-stdin "$registry" >/dev/null
docker tag "$local_image" "$repo:$tag"
docker push "$repo:$tag" | tail -1
echo "pushed $repo:$tag"
