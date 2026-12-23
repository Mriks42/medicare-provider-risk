#!/usr/bin/env bash
# Run a one-off task for the deployed app and wait for it; prints its exit code and log tail.
#
#   infra/scripts/run-app-task.sh bootstrap   database roles, schemas and extensions (as the RDS
#                                             master user; once per new database, idempotent)
#   infra/scripts/run-app-task.sh user        the demo account from .env DEMO_USER_EMAIL (password
#                                             from Secrets Manager); skipped if it exists
#   infra/scripts/run-app-task.sh password    set the demo account's password to the one in
#                                             Secrets Manager (after DEMO_USER_PASSWORD changed in .env
#                                             and `make app-secrets`)
#   infra/scripts/run-app-task.sh load        the latest serving export from S3 into RDS
#                                             (pipeline image, no Snowflake; about 5-10 minutes)
set -euo pipefail
cd "$(dirname "$0")/../.."

kind="${1:?usage: $0 bootstrap|user|password|load}"
profile="${TF_AWS_PROFILE:-mpr}"
region="${AWS_REGION:-us-east-2}"
env_dir="infra/terraform/environments/${TF_ENV:-dev}"
tf() { AWS_PROFILE="$profile" terraform -chdir="$env_dir" output -json "$1"; }

app="$(tf app_task)"
pipe="$(tf pipeline_task)"
get() { python3 -c "import json, sys; d = json.loads(sys.argv[1]); v = d$2; print(','.join(v) if isinstance(v, list) else v)" "$1"; }
cluster="$(get "$pipe" "['cluster']")"
subnets="$(get "$app" "['subnets']")"

case "$kind" in
  bootstrap)
    taskdef="$(get "$app" "['bootstrap_task_definition']")"
    sg="$(get "$app" "['security_groups']['api']")"
    container="bootstrap"
    command='["python", "-m", "mpr_api.cli", "bootstrap-db"]'
    log_group="/ecs/mpr-${TF_ENV:-dev}/bootstrap"
    ;;
  user|password)
    email="$(grep -E '^DEMO_USER_EMAIL=' .env | cut -d= -f2- | tr -d '"'"'"' ')"
    [ -n "$email" ] || { echo "set DEMO_USER_EMAIL in .env"; exit 1; }
    taskdef="$(get "$app" "['bootstrap_task_definition']")"
    sg="$(get "$app" "['security_groups']['api']")"
    container="bootstrap"
    if [ "$kind" = user ]; then
      command="[\"python\", \"-m\", \"mpr_api.cli\", \"create-user\", \"--email\", \"$email\", \"--name\", \"Demo Investigator\", \"--if-missing\"]"
    else  # the password comes from the task's MPR_USER_PASSWORD secret, never the command line
      command="[\"python\", \"-m\", \"mpr_api.cli\", \"set-password\", \"--email\", \"$email\"]"
    fi
    log_group="/ecs/mpr-${TF_ENV:-dev}/bootstrap"
    ;;
  load)
    taskdef="$(get "$pipe" "['task_definition']")"
    sg="$(get "$app" "['pipeline_security_group']")"
    container="pipeline"
    command='["postgres_load"]'
    log_group="/ecs/mpr-${TF_ENV:-dev}/pipeline"
    ;;
  *) echo "unknown task: $kind"; exit 1 ;;
esac
[ -n "$taskdef" ] || { echo "the app is down (no task definition): make app-up first"; exit 1; }

task="$(aws ecs run-task --profile "$profile" --region "$region" \
  --cluster "$cluster" --task-definition "$taskdef" --launch-type FARGATE --count 1 \
  --started-by "make-app-$kind" \
  --network-configuration "awsvpcConfiguration={subnets=[$subnets],securityGroups=[$sg],assignPublicIp=ENABLED}" \
  --overrides "{\"containerOverrides\": [{\"name\": \"$container\", \"command\": $command}]}" \
  --query 'tasks[0].taskArn' --output text)"
echo "started $kind: ${task##*/}"
aws ecs wait tasks-stopped --profile "$profile" --region "$region" --cluster "$cluster" --tasks "$task" \
  || aws ecs wait tasks-stopped --profile "$profile" --region "$region" --cluster "$cluster" --tasks "$task"
code="$(aws ecs describe-tasks --profile "$profile" --region "$region" --cluster "$cluster" --tasks "$task" \
  --query "tasks[0].containers[?name=='$container'].exitCode | [0]" --output text)"
reason="$(aws ecs describe-tasks --profile "$profile" --region "$region" --cluster "$cluster" --tasks "$task" \
  --query 'tasks[0].stoppedReason' --output text)"
echo "--- last log lines ($log_group)"
aws logs tail "$log_group" --profile "$profile" --region "$region" --since 30m --format short | tail -15
echo "--- $kind exit code: $code ($reason)"
[ "$code" = "0" ]
