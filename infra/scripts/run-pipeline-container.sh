#!/usr/bin/env bash
# Run the pipeline image on the laptop the way ECS runs it in AWS:
#   - the Snowflake key arrives as the environment variable SNOWFLAKE_PIPELINE_PRIVATE_KEY
#     (in ECS: a secret from Secrets Manager), never as a file in the image;
#   - AWS access comes from short-lived credentials of the mpr-pipeline role (in ECS: the task
#     role), exported for this one command only;
#   - Postgres is the local Docker one if it is running (in AWS, until M8: none).
#
# Usage: infra/scripts/run-pipeline-container.sh <image> [job] [--config JSON]
set -euo pipefail

image="${1:?usage: $0 <image> [job] [args...]}"
shift
cd "$(dirname "$0")/../.."

# Values from .env (no AWS_PROFILE: the container gets plain credentials instead).
set -a
# shellcheck disable=SC1091
. ./.env
set +a

SNOWFLAKE_PIPELINE_PRIVATE_KEY="$(cat "${SNOWFLAKE_PIPELINE_PRIVATE_KEY_PATH:-./keys/mpr_pipeline_svc.p8}")"
export SNOWFLAKE_PIPELINE_PRIVATE_KEY
eval "$(aws configure export-credentials --profile "${AWS_PROFILE:-mpr-pipeline}" --format env)"
# These are cached role-chain credentials (at most 1 hour). A run that outlives them fails with
# ExpiredToken; ECS refreshes task-role credentials itself, so this only affects local runs.
echo "AWS credentials for the container expire at ${AWS_CREDENTIAL_EXPIRATION:-unknown}" >&2

pg_args=()
if docker compose --env-file .env -f infra/docker-compose.yml ps --status running postgres 2>/dev/null | grep -q postgres; then
  pg_args=(-e POSTGRES_HOST=host.docker.internal -e POSTGRES_PORT -e POSTGRES_DB -e POSTGRES_USER -e POSTGRES_PASSWORD)
fi

exec docker run --rm \
  -e ENV=local-container \
  -e AWS_REGION -e LAKE_BUCKET \
  -e AWS_ACCESS_KEY_ID -e AWS_SECRET_ACCESS_KEY -e AWS_SESSION_TOKEN \
  -e SNOWFLAKE_ACCOUNT -e SNOWFLAKE_DATABASE \
  -e SNOWFLAKE_PIPELINE_USER -e SNOWFLAKE_PIPELINE_ROLE -e SNOWFLAKE_PIPELINE_WAREHOUSE \
  -e SNOWFLAKE_PIPELINE_PRIVATE_KEY \
  -e HTTP_USER_AGENT \
  ${pg_args[@]+"${pg_args[@]}"} \
  "$image" "$@"
