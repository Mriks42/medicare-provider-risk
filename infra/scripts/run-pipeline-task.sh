#!/usr/bin/env bash
# Start the pipeline Fargate task once, now: the same task definition, subnets and security group
# that the monthly EventBridge rule uses. Prints the task ARN; follow it with `make pipeline-logs`.
#
# Usage: infra/scripts/run-pipeline-task.sh [job]     (default: the image's monthly_job)
set -euo pipefail
cd "$(dirname "$0")/../.."

profile="${TF_AWS_PROFILE:-mpr}"
region="${AWS_REGION:-us-east-2}"
env_dir="infra/terraform/environments/${TF_ENV:-dev}"

task_json="$(AWS_PROFILE="$profile" terraform -chdir="$env_dir" output -json pipeline_task)"
field() { python3 -c "import json, sys; d = json.loads(sys.argv[1]); v = d['$1']; print(','.join(v) if isinstance(v, list) else v)" "$task_json"; }

cluster="$(field cluster)"
task_definition="$(field task_definition)"
subnets="$(field subnets)"
security_group="$(field security_group)"

overrides='{}'
if [ -n "${1:-}" ]; then
  overrides="{\"containerOverrides\": [{\"name\": \"pipeline\", \"command\": [\"$1\"]}]}"
fi

aws ecs run-task \
  --profile "$profile" --region "$region" \
  --cluster "$cluster" \
  --task-definition "$task_definition" \
  --launch-type FARGATE \
  --count 1 \
  --started-by "make-pipeline-run-aws" \
  --network-configuration "awsvpcConfiguration={subnets=[$subnets],securityGroups=[$security_group],assignPublicIp=ENABLED}" \
  --overrides "$overrides" \
  --query 'tasks[0].taskArn' --output text
