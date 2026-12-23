# Runbook

How to operate Medicare Provider Risk: the app in AWS, the monthly pipeline, keys and secrets, and
what to do when something breaks. Every command runs from the repository root on the laptop.

> **Prioritization, not a fraud verdict.** The scores rank providers whose billing resembles that of
> providers later excluded for fraud-related reasons. They are a reason to look, never evidence.

## Before anything: credentials

| What | How |
|---|---|
| Terraform and the app commands | AWS profile `mpr`. If a command says the credentials expired, or EC2 answers `AuthFailure`, sign in again: `aws login --profile mpr`. |
| Which AWS account | The project's account in us-east-2: the one holding the `mpr-tfstate-*` bucket (`aws sts get-caller-identity --profile mpr` shows it). Sign in with the AWS Builder ID that owns it. If the browser opens a profile signed in to a different Builder ID, copy the link the command prints into a browser profile signed in to the right one, and keep the command running. In the terminal, answer `y` to "overwrite" only when it names the project's account. |
| Pipeline commands | AWS profile `mpr-pipeline` (from `.env`), which assumes the pipeline role with the `mpr` sign-in. |
| Snowflake | Key pairs in `keys/` (git-ignored) for `MPR_PIPELINE_SVC` and `MPR_AGENT_SVC`. Admin SQL is run by the owner in Snowsight; code never uses ACCOUNTADMIN. |
| App secrets | `.env` on the laptop → Secrets Manager with `make app-secrets`. Never in code, images, Terraform state or logs. |

## The app in AWS

```
Browser → CloudFront (web files from S3; /api/* →) API Gateway HTTP API → VPC Link → Cloud Map
        → ECS Fargate "api" (FastAPI) → RDS PostgreSQL (private)
          ECS Fargate "worker" (CSV exports, Ask the data, briefs) → RDS, S3 exports, Snowflake, Claude
```

What is deployed is recorded in `infra/terraform/environments/dev/deploy.auto.tfvars` (git-ignored,
written by the make targets): image tags, whether the app is up, whether it is installed.
`make app-status` prints it with the URL and the ECS services.

### Take it down and bring it up

The app costs about $1.30 a day while up and about $2 a month while down (COSTS.md). Keep it up only
for demos.

| Command | What happens | Time |
|---|---|---|
| `make app-down` | Plans, asks, applies `app_enabled=false`: RDS takes a final snapshot and is deleted; the ECS services, API Gateway, VPC Link and Cloud Map go. CloudFront, the web files, secrets, roles and images stay, so the URL stays the same (sign-in fails while down). | 10 min |
| `make app-up` | Finds the newest final snapshot, plans, asks, applies `app_enabled=true`. RDS is restored from the snapshot with all data and accounts; the services start. | 15 min |
| `YES=1 make app-up` | The same without the question (for scripts). | |

If the monthly pipeline ran while the app was down, the restored database has the older data:
run `make app-load` after `app-up`.

### Remove it completely (`$0`)

`make app-destroy` (app must be down) removes what `app-down` keeps: the three app secrets, the
execution roles, every final database snapshot and the api and worker images. It shows the plan and
the snapshot names and asks first. Lost for good: user accounts other than the demo account, export
job history, the AI usage logs. Not lost: all provider data (it lives in S3 and Snowflake and is
reloaded). CloudFront and the empty web bucket stay (free), so the URL survives.

To come back: `make app-push`, `make app-install` (secrets and roles, then fills the secrets from
`.env`), `make app-up`, `make app-init`, `make web-deploy`. About 30 minutes.

### First start on a new database

`make app-up` without a snapshot creates an empty database. Then `make app-init`, which runs:

1. `make app-bootstrap`: one-off task as the RDS master user. Creates the roles `mpr_app` (API and
   worker: owns schema `app`, reads `serving`) and `mpr_loader` (pipeline: owns `serving`), their
   passwords from Secrets Manager, and the `vector` and `pg_trgm` extensions. Safe to re-run.
2. `make app-load`: one-off task with the pipeline image: loads the newest serving export from S3
   (no Snowflake). About 5–10 minutes.
3. `make app-user`: creates the demo account from `.env` `DEMO_USER_EMAIL` (password from Secrets
   Manager). Skipped if it exists.
4. `make app-restart`: new deployments of api and worker, waits until stable. Needed because their
   first tasks started before the database had roles.

Each one-off task prints its exit code and the last log lines.

### Deploy a new version

Commit first: image tags are the commit, and the build refuses a dirty tree.

| Change | Command |
|---|---|
| API, worker or pipeline code | `make deploy`: builds the three arm64 images, pushes them, records the tags, plans, asks, applies (new task definitions; ECS rolls the services with a circuit breaker that rolls back a failing deploy), then publishes the web build. |
| Web only | `make web-deploy`: `npm run build`, S3 sync (hashed assets cached for a year, `index.html` never), CloudFront invalidation. |
| Terraform only | `make tf-plan`, read it, `make tf-apply`. |

GitHub Actions runs CI only (`.github/workflows/ci.yml`): this account's SCP blocks GitHub OIDC
providers, and long-lived AWS keys in GitHub are not an option.

### Watch it

| Where | What |
|---|---|
| The app's Data health page | Freshness, pipeline runs, dbt tests, live check, drift, AI usage and cost. |
| `aws logs tail /ecs/mpr-dev/api --follow --profile mpr` | API logs (also `/ecs/mpr-dev/worker`, `/ecs/mpr-dev/bootstrap`, `/aws/apigateway/mpr-dev-api` for access logs without query strings). |
| Email | SNS topic `mpr-dev-alerts`: API 5xx (≥ 5 in 5 minutes), worker errors, a failed pipeline task. AWS Budgets emails the budget alerts directly. |

## The monthly pipeline

EventBridge starts the Fargate task `mpr-dev-pipeline` at **09:00 UTC on the 12th** of each month.
It runs `monthly_job` in-process (Dagster without a daemon): ingest the newest CMS year and LEIE,
dbt clean layer, NPI matching, features, scoring (skipped when nothing changed), monitoring, the
serving export to S3 and, while the app is up, the load into RDS. A month without new data takes
about 15 minutes and about 0.25 Snowflake credits. Every run is a row in `MPR.OPS.PIPELINE_RUNS`.

### Rerun a failed month

1. Find out why: the failure email names the task; `make pipeline-logs`, or the run on the Data
   health page (status, step, error). dbt failures are in `MPR.OPS.DBT_RESULTS`.
2. Fix the cause (data source moved, credentials, code). Code fixes need a new image: commit, then
   `make deploy` (or `make pipeline-image pipeline-push` and `make tf-plan PIPELINE_TAG=<commit>`,
   `make tf-apply`).
3. Run it again: `make pipeline-run-aws` (the whole `monthly_job`). Every step is idempotent: files
   already in the lake are not downloaded again, scoring is skipped when its inputs did not change.
   To run one part: `make pipeline-run-aws JOB=export_job` (also `ingest_job`, `clean_job`,
   `features_job`, `scoring_job`, `monitoring_job`, `guidance_job`).
4. Optional: leave a note on the failed run for the Data health page:
   `uv run python -m mpr_pipeline.run --annotate RUN_KEY "what happened"`.

The same jobs run from the laptop against the real Snowflake and lake: `make monthly`,
`make export`, or the container with `make pipeline-run-local JOB=...`.

### Turn the schedule off

Set `pipeline_schedule_enabled = false` in `terraform.tfvars`, then `make tf-plan` and
`make tf-apply`. Do this before the Snowflake trial ends (about 2027-01-28) unless Snowflake moves to
pay-as-you-go; otherwise the February run fails and emails an alert.

## Rotate keys and secrets

| Secret | Steps |
|---|---|
| Claude API key | Put the new key in `.env` (`ANTHROPIC_API_KEY`), `make app-secrets`, `make app-restart`. Revoke the old key in the Claude Console. Empty key: the worker stops offering AI features and the rest keeps working. |
| JWT signing key | `make app-secrets ROTATE=jwt`, then `make app-restart`. Everyone signs in again. |
| Database passwords (`mpr_app`, `mpr_loader`) | `make app-secrets ROTATE=db`, `make app-bootstrap` (sets them on the database), `make app-restart`. New connections fail for the minute between the two steps. The pipeline reads the new loader password at its next start. |
| RDS master password | Managed by RDS in Secrets Manager (`rds!db-…`), rotated by AWS. The bootstrap task reads it at run time. |
| Demo account password | Change `DEMO_USER_PASSWORD` in `.env` (12+ characters), `make app-secrets`, `make app-password`. Locally: `make create-user` / `uv run python -m mpr_api.cli set-password --email ...`. |
| Snowflake key pairs | 1. Generate the new pair: `openssl genrsa 2048 \| openssl pkcs8 -topk8 -inform PEM -out keys/mpr_pipeline_svc.new.p8 -nocrypt` and `openssl rsa -in keys/mpr_pipeline_svc.new.p8 -pubout -out keys/mpr_pipeline_svc.new.pub`. 2. The owner runs in Snowsight: `ALTER USER MPR_PIPELINE_SVC SET RSA_PUBLIC_KEY_2 = '<body of the .pub file, no BEGIN/END lines>';` 3. Switch: move the new files over `keys/mpr_pipeline_svc.p8` / `.pub`, and in AWS `aws secretsmanager put-secret-value --profile mpr --secret-id mpr-dev/snowflake/pipeline-private-key --secret-string file://keys/mpr_pipeline_svc.p8`. 4. Test: `make monitor` locally, `make pipeline-run-aws JOB=monitoring_job` in AWS. 5. The owner removes the old key: `ALTER USER MPR_PIPELINE_SVC UNSET RSA_PUBLIC_KEY;` The agent key works the same way (`MPR_AGENT_SVC`, `keys/mpr_agent_svc.p8`, secret `mpr-dev/snowflake/agent-private-key`), and the worker needs `make app-restart` after step 3. |

## When something breaks

| Symptom | Likely cause and fix |
|---|---|
| Terraform or the AWS CLI: `AuthFailure` from EC2, other services fine | The sign-in session went stale for EC2: `aws login --profile mpr`, signing in to the project's account (see above). An apply cut short by it leaves resources "tainted": check with `terraform state show`, and `terraform untaint` the ones that exist. |
| The site loads but sign-in fails with a network error | The app is down (`make app-status`), or the API is restarting. `make app-up`, or look at the api logs. |
| API answers 503 "database unavailable" | RDS not reachable or the roles are missing: after a new database, `make app-init`. |
| Ask the data and briefs are missing from the app | No worker with a fresh heartbeat offers them: the worker is down, the Claude key is empty, or (Ask the data only) Snowflake refused the agent key or the trial ended. The worker log says which at start. |
| A deploy rolled back | The ECS circuit breaker stopped a deploy whose tasks failed to start or stay healthy. `aws ecs describe-services --cluster mpr-dev --services api --profile mpr` shows the events; the task logs show the error. Fix, commit, `make deploy`. |
| CloudFront shows an old page after `make web-deploy` | The invalidation takes a minute or two. `index.html` is never cached by browsers. |
| Restore the app's data | `make app-down` then `make app-up` restores the newest final snapshot (RDS also keeps 1 day of automated backups while it runs). The provider data can always be reloaded with `make app-load`; user accounts and job history exist only in the database and its snapshots. |
