# Medicare Provider Risk: developer commands. Run `make help`.
# Works with the GNU make 3.81 that ships with macOS.

SHELL := /bin/bash

TF_ENV      ?= dev
AWS_REGION  ?= us-east-2
# Terraform runs as your `aws login` session. Pipeline runs take AWS_PROFILE from .env
# (mpr-pipeline, the least-privilege role), so it is not exported globally here.
TF_AWS_PROFILE ?= mpr
TF_VERSION     ?= 1.17.3
TFA := AWS_PROFILE=$(TF_AWS_PROFILE) terraform

TF_ROOT      := infra/terraform
TF_BOOTSTRAP := $(TF_ROOT)/bootstrap
TF_DIR       := $(TF_ROOT)/environments/$(TF_ENV)

# Use a local terraform when it's installed. Otherwise fall back to Docker, but only
# for fmt and validate: bootstrap, plan and apply need a local install and AWS credentials.
TF ?= $(shell command -v terraform >/dev/null 2>&1 && echo terraform || echo "docker run --rm -v $(CURDIR):/w -w /w hashicorp/terraform:$(TF_VERSION)")

DAGSTER_HOME := $(CURDIR)/.dagster_home
export DAGSTER_HOME
DAGSTER_MODULE := mpr_pipeline.definitions

# dbt reads credentials from environment variables: load .env, and give it an absolute key path
# because dbt runs from dbt/.
DBT_ENV := set -a && . ./.env && set +a && \
	export DBT_SNOWFLAKE_PRIVATE_KEY_PATH="$(CURDIR)/$${SNOWFLAKE_PIPELINE_PRIVATE_KEY_PATH\#./}" &&
DBT := cd dbt && uv run dbt

.DEFAULT_GOAL := help
.PHONY: help setup test lint dagster-dev ingest-dev clean-dev features-dev train-dev train-all train-all-3y feature-examples dbt-ci dbt-parse dbt-build dbt-fixtures tf-outputs tf-fmt tf-fmt-check tf-validate tf-bootstrap tf-init tf-plan tf-apply app-up app-down \
	score monitor export monthly guidance ai-eval mlflow-push pg-up pg-down pg-load pg-psql \
	stack-up stack-down dagster-ui db-migrate create-user api-dev worker-dev web-dev web-test e2e \
	pipeline-image pipeline-push pipeline-run-local pipeline-run-aws pipeline-logs \
	app-images app-push app-secrets app-bootstrap app-load app-user app-password app-init app-restart app-destroy app-install web-deploy deploy app-status

help: ## Show available targets
	@awk 'BEGIN {FS = ":.*## "} /^[a-zA-Z0-9_-]+:.*## / {printf "  %-14s %s\n", $$1, $$2}' $(MAKEFILE_LIST)

# ---------------------------------------------------------------------
# Python
# ---------------------------------------------------------------------
setup: ## Install Python 3.12 and all dependencies from uv.lock
	uv sync --frozen

test: ## Run the Python tests
	uv run pytest

lint: ## Lint, check formatting and type-check
	uv run ruff check .
	uv run ruff format --check .
	uv run mypy libs/common/src pipeline/src ml/src ai/src apps/api/src apps/worker/src

dagster-dev: ## Open the Dagster UI at http://localhost:3000
	@mkdir -p $(DAGSTER_HOME)
	uv run dagster dev -m $(DAGSTER_MODULE)

ingest-dev: dbt-parse ## Ingest the dev-scope CMS years and LEIE into S3 and Snowflake RAW
	@mkdir -p $(DAGSTER_HOME)
	uv run dagster job execute -m $(DAGSTER_MODULE) -j ingest_job

clean-dev: dbt-parse ## dbt clean layer + LEIE->NPI matching on Snowflake (slow first run: NPI Registry API)
	@mkdir -p $(DAGSTER_HOME)
	uv run dagster job execute -m $(DAGSTER_MODULE) -j clean_job

features-dev: dbt-parse ## dbt features and labels on Snowflake, with the no-leakage tests
	@mkdir -p $(DAGSTER_HOME)
	uv run dagster job execute -m $(DAGSTER_MODULE) -j features_job

# ---------------------------------------------------------------------
# dbt
# ---------------------------------------------------------------------
dbt-ci: ## dbt build on the synthetic fixtures with dbt-duckdb (no Snowflake, AWS or downloads)
	$(DBT) build --target ci --profiles-dir .

dbt-parse: ## Write dbt/target/manifest.json (Dagster reads it to build the dbt assets)
	@$(DBT_ENV) $(DBT) parse --target snowflake --profiles-dir . --quiet

dbt-build: ## dbt build on Snowflake (ARGS="--select provider_year" to narrow it)
	$(DBT_ENV) $(DBT) build --target snowflake --profiles-dir . $(ARGS)

train-dev: ## Train + evaluate the 4 models on 2021/2022/2023; MLflow; docs/results/dev_2y.md
	uv run python -m mpr_ml.train --scope dev

train-all: ## Train 2014-2021, validate 2022, test 2023; registers the LightGBM model
	uv run python -m mpr_ml.train --scope all --trials 30

train-all-3y: ## 3-year label window sensitivity check (train 2014-2020, valid 2021, test 2022)
	uv run python -m mpr_ml.train --scope all --window 3 --trials 30

feature-examples: ## Print 5 example provider-years in plain English (Snowflake)
	uv run python -m mpr_ml.show_examples

dbt-fixtures: ## Regenerate the synthetic CSV fixtures in dbt/fixtures
	uv run python dbt/fixtures/generate_fixtures.py

# ---------------------------------------------------------------------
# Production pipeline (M5): scoring, monitoring, export. Each run is recorded in
# MPR.OPS.PIPELINE_RUNS by mpr_pipeline.run, the same entry point the Fargate task uses.
# ---------------------------------------------------------------------
RUN_JOB := uv run python -m mpr_pipeline.run
FORCE_SCORING := '{"ops": {"provider_scoring": {"config": {"force": true}}}}'

score: dbt-parse ## Score 2022+ with the champion (skipped if nothing changed; FORCE=1 re-scores)
	@mkdir -p $(DAGSTER_HOME)
	$(RUN_JOB) scoring_job $(if $(FORCE),--config $(FORCE_SCORING))

monitor: dbt-parse ## Source freshness + live check
	@mkdir -p $(DAGSTER_HOME)
	$(RUN_JOB) monitoring_job

export: dbt-parse ## dbt serving tables -> lake Parquet (serving/) -> local Postgres
	@mkdir -p $(DAGSTER_HOME)
	$(RUN_JOB) export_job

monthly: dbt-parse ## The full monthly refresh, exactly as EventBridge runs it in AWS
	@mkdir -p $(DAGSTER_HOME)
	$(RUN_JOB) monthly_job

guidance: dbt-parse ## OIG guidance docs -> lake -> passages + vectors (Snowflake), and the AGENT views (M7)
	@mkdir -p $(DAGSTER_HOME)
	$(RUN_JOB) guidance_job

# PART=guidance|schema|checker|ask|brief|all (several: PART="ask brief"). The default runs the
# parts that need no LLM; ask and brief need ANTHROPIC_API_KEY (and Snowflake for ask).
AI_EVAL_PARTS ?= $(or $(PART),guidance schema checker)
ai-eval: ## AI evaluation -> docs/ai_eval.md (PART=ask|brief|all; default: the parts without an LLM)
	uv run python -m mpr_ai.eval.run $(foreach p,$(AI_EVAL_PARTS),--part $(p))

mlflow-push: ## Upload mlruns/mlflow.db to the lake (the copy the Fargate task reads)
	uv run python -m mpr_ml.registry push

# ---------------------------------------------------------------------
# Local Postgres (serving database)
# ---------------------------------------------------------------------
COMPOSE := docker compose --env-file .env -f infra/docker-compose.yml

pg-up: ## Start local Postgres + pgvector on 127.0.0.1:5432 (credentials from .env)
	$(COMPOSE) up -d --wait postgres

pg-down: ## Stop local Postgres (the data volume stays)
	$(COMPOSE) down

pg-load: ## Rebuild local Postgres from the latest serving export in the lake (no Snowflake)
	uv run python -m mpr_pipeline.postgres_load

pg-psql: ## psql into local Postgres
	$(COMPOSE) exec postgres sh -c 'psql -U "$$POSTGRES_USER" -d "$$POSTGRES_DB"'

# ---------------------------------------------------------------------
# The app (M6): API, worker, web. Locally with Docker Compose, or as dev servers.
# ---------------------------------------------------------------------
stack-up: ## Postgres + API + worker + web at http://localhost:8080 (MASK_PROVIDER_NAMES=true for demos)
	$(COMPOSE) up -d --build --wait postgres api worker web

stack-down: ## Stop the app stack (data volumes stay)
	$(COMPOSE) --profile dagster down

dagster-ui: ## Dagster UI in Docker at http://localhost:3000 (browse assets and lineage)
	$(COMPOSE) --profile dagster up -d --build dagster

db-migrate: ## Apply the app schema migrations (Alembic) to the database in .env
	uv run python -m mpr_api.cli migrate

create-user: ## Create an investigator: make create-user EMAIL=a@b.org NAME="A B" (asks for a password)
	uv run python -m mpr_api.cli create-user --email "$(EMAIL)" --name "$(NAME)"

api-dev: ## API with reload on :8000 (exports to ./data, not the lake)
	STORAGE_BACKEND=local LOCAL_DATA_DIR=./data uv run uvicorn mpr_api.main:app --reload --port 8000

worker-dev: ## Worker against the database in .env (exports to ./data)
	STORAGE_BACKEND=local LOCAL_DATA_DIR=./data uv run python -m mpr_worker.main

web-dev: ## Vite dev server on :5173, proxying /api to :8000
	cd apps/web && npm run dev

web-test: ## Type-check, unit tests and build of the web app
	cd apps/web && npm run typecheck && npm test && npm run build

e2e: ## Playwright smoke test against BASE_URL (default the dev server); SCREENSHOTS=1 saves docs/screenshots/m6
	set -a && . ./.env && set +a && cd apps/web && npx playwright test

# ---------------------------------------------------------------------
# Pipeline container (ECR) and the Fargate task
# ---------------------------------------------------------------------
IMAGE_TAG   ?= $(shell git rev-parse --short=12 HEAD)
LOCAL_IMAGE := mpr-pipeline:$(IMAGE_TAG)

pipeline-image: ## Build the pipeline image (linux/arm64), tagged with the current commit
	@git diff --quiet HEAD -- pipeline ml ai libs dbt pyproject.toml uv.lock || \
	  (echo "Uncommitted changes in the image sources: commit first (the tag is the commit)."; exit 1)
	@# --provenance/--sbom off: one image manifest per push. Attestations add untagged ECR entries
	@# that count toward the "keep the last 5" lifecycle rule and could expire a live image's parts.
	docker build --platform linux/arm64 --provenance=false --sbom=false -f pipeline/Dockerfile \
	  --build-arg GIT_SHA=$(IMAGE_TAG) -t $(LOCAL_IMAGE) .

pipeline-push: pipeline-image ## Push the image to ECR as mpr-dev/pipeline:<commit>
	infra/scripts/push-pipeline-image.sh $(LOCAL_IMAGE) $(IMAGE_TAG)

pipeline-run-local: ## Run the image locally against Snowflake + the lake (JOB=monthly_job)
	infra/scripts/run-pipeline-container.sh $(LOCAL_IMAGE) $(or $(JOB),monthly_job)

pipeline-run-aws: ## Start the pipeline task in AWS now (JOB=monthly_job by default, the task EventBridge starts)
	infra/scripts/run-pipeline-task.sh $(JOB)

pipeline-logs: ## Follow the pipeline task logs in CloudWatch
	AWS_PROFILE=$(TF_AWS_PROFILE) aws logs tail /ecs/mpr-$(TF_ENV)/pipeline --follow --region $(AWS_REGION)

# ---------------------------------------------------------------------
# Terraform
# ---------------------------------------------------------------------
tf-fmt: ## Format all Terraform files
	$(TF) -chdir=$(TF_ROOT) fmt -recursive

tf-fmt-check: ## Check Terraform formatting (used by CI)
	$(TF) -chdir=$(TF_ROOT) fmt -recursive -check

tf-validate: ## Validate bootstrap and the environment (no backend, no AWS credentials)
	$(TF) -chdir=$(TF_BOOTSTRAP) init -backend=false -input=false >/dev/null
	$(TF) -chdir=$(TF_BOOTSTRAP) validate
	$(TF) -chdir=$(TF_DIR) init -backend=false -input=false >/dev/null
	$(TF) -chdir=$(TF_DIR) validate

tf-bootstrap: ## Create the Terraform state bucket (run once) and write backend.hcl
	$(TFA) -chdir=$(TF_BOOTSTRAP) init -input=false
	$(TFA) -chdir=$(TF_BOOTSTRAP) apply -var region=$(AWS_REGION)
	@bucket=$$($(TFA) -chdir=$(TF_BOOTSTRAP) output -raw state_bucket); \
	printf 'bucket       = "%s"\nkey          = "medicare-provider-risk/%s/terraform.tfstate"\nregion       = "%s"\nuse_lockfile = true\nencrypt      = true\n' \
	  "$$bucket" "$(TF_ENV)" "$(AWS_REGION)" > $(TF_DIR)/backend.hcl; \
	echo "Wrote $(TF_DIR)/backend.hcl (git-ignored)"

tf-init: ## Initialise the environment with the S3 backend
	$(TFA) -chdir=$(TF_DIR) init -backend-config=backend.hcl -input=false

tf-plan: ## Plan the environment as deployed (deploy.auto.tfvars), save it to tfplan (PIPELINE_TAG=<commit> overrides)
	$(TFA) -chdir=$(TF_DIR) plan -out=tfplan $(if $(PIPELINE_TAG),-var pipeline_image_tag=$(PIPELINE_TAG))

tf-apply: ## Apply the saved plan (review the tf-plan output first)
	$(TFA) -chdir=$(TF_DIR) apply tfplan

tf-outputs: ## Show Terraform outputs (bucket, roles, ECR URLs)
	$(TFA) -chdir=$(TF_DIR) output

# ---------------------------------------------------------------------
# The app in AWS (M8). Deploys run from the laptop with `aws login --profile mpr` (GitHub OIDC is
# blocked on this account). What is deployed is recorded in the git-ignored
# environments/dev/deploy.auto.tfvars (image tags, app on/off), so every plan starts from it.
# app-up / app-down ask before applying; YES=1 skips the question.
# ---------------------------------------------------------------------
DEPLOY_VARS := uv run python infra/scripts/deploy_vars.py
CONFIRM = @[ "$(YES)" = 1 ] || { read -p "$(1) [y/N] " a; [ "$$a" = y ]; }

app-images: ## Build the api, worker and pipeline images (linux/arm64), tagged with the commit
	@git diff --quiet HEAD -- apps libs ai pipeline ml dbt pyproject.toml uv.lock || \
	  (echo "Uncommitted changes in the image sources: commit first (the tag is the commit)."; exit 1)
	docker build --platform linux/arm64 --provenance=false --sbom=false -f apps/api/Dockerfile -t mpr-api:$(IMAGE_TAG) .
	docker build --platform linux/arm64 --provenance=false --sbom=false -f apps/worker/Dockerfile -t mpr-worker:$(IMAGE_TAG) .
	$(MAKE) pipeline-image

app-push: app-images ## Push the three images to ECR and record their tags
	infra/scripts/push-image.sh mpr-api:$(IMAGE_TAG) api $(IMAGE_TAG)
	infra/scripts/push-image.sh mpr-worker:$(IMAGE_TAG) worker $(IMAGE_TAG)
	infra/scripts/push-image.sh $(LOCAL_IMAGE) pipeline $(IMAGE_TAG)
	$(DEPLOY_VARS) app_image_tag=$(IMAGE_TAG) pipeline_image_tag=$(IMAGE_TAG)

app-secrets: ## Fill the app's secrets in Secrets Manager from .env (never printed; ROTATE=jwt|db)
	uv run python infra/scripts/app_secrets.py $(if $(ROTATE),--rotate $(ROTATE))

app-up: ## Bring the app up: restores the newest DB snapshot, plans, asks, applies (hourly-billed)
	@! $(DEPLOY_VARS) --show | grep -qx "app_installed = false" || \
	  { echo "The app was removed (make app-destroy). First: make app-push, then make app-install."; exit 1; }
	@snap=$$(infra/scripts/latest-db-snapshot.sh); \
	  echo "database: $${snap:-new and empty (afterwards: make app-init)}"; \
	  $(TFA) -chdir=$(TF_DIR) plan -out=tfplan -var app_enabled=true -var db_snapshot_identifier=$$snap && \
	  echo "$$snap" > $(TF_DIR)/.snapshot
	$(call CONFIRM,Apply this plan? The app is billed by the hour while it is up.)
	$(TFA) -chdir=$(TF_DIR) apply tfplan
	$(DEPLOY_VARS) app_enabled=true db_snapshot_identifier=$$(cat $(TF_DIR)/.snapshot)
	@echo "app: $$($(TFA) -chdir=$(TF_DIR) output -raw app_url)"

app-down: ## Take the app down (final DB snapshot first); CloudFront, the web bucket and secrets stay
	$(TFA) -chdir=$(TF_DIR) plan -out=tfplan -var app_enabled=false
	$(call CONFIRM,Apply this plan? The database is snapshotted and then deleted.)
	$(TFA) -chdir=$(TF_DIR) apply tfplan
	$(DEPLOY_VARS) app_enabled=false

app-destroy: ## Remove what app-down keeps (secrets, roles, DB snapshots, app images): the app then costs $0
	@! $(DEPLOY_VARS) --show | grep -qx "app_enabled = true" || { echo "The app is up: make app-down first."; exit 1; }
	$(TFA) -chdir=$(TF_DIR) plan -out=tfplan -var app_enabled=false -var app_installed=false
	@echo "Also removed afterwards: database snapshots [$$(infra/scripts/latest-db-snapshot.sh --all | tr '\n' ' ')] and the api and worker images in ECR."
	$(call CONFIRM,Apply this plan and remove those? Accounts, job history and AI logs are gone for good.)
	$(TFA) -chdir=$(TF_DIR) apply tfplan
	$(DEPLOY_VARS) app_installed=false app_image_tag= db_snapshot_identifier=
	infra/scripts/app-remove-leftovers.sh
	@echo "Removed. CloudFront and the empty web bucket stay (free). To come back: make app-push app-install app-up app-init web-deploy"

app-install: ## After app-destroy: put back the app's secrets and roles (about $1.20/month), then fill the secrets
	$(TFA) -chdir=$(TF_DIR) plan -out=tfplan -var app_installed=true -var app_enabled=false
	$(call CONFIRM,Apply this plan? Secrets and roles only; nothing hourly-billed.)
	$(TFA) -chdir=$(TF_DIR) apply tfplan
	$(DEPLOY_VARS) app_installed=true
	uv run python infra/scripts/app_secrets.py

app-bootstrap: ## One-off task: database roles, schemas and extensions (new database only)
	infra/scripts/run-app-task.sh bootstrap

app-load: ## One-off task: load the latest serving export from S3 into RDS (no Snowflake)
	infra/scripts/run-app-task.sh load

app-user: ## One-off task: create the demo account from .env DEMO_USER_* (skipped if it exists)
	infra/scripts/run-app-task.sh user

app-password: ## One-off task: set the demo account's password to DEMO_USER_PASSWORD (after app-secrets)
	infra/scripts/run-app-task.sh password

app-init: app-bootstrap app-load app-user app-restart ## First start on a new, empty database

app-restart: ## Restart the api and worker services and wait until they are stable
	@for s in api worker; do AWS_PROFILE=$(TF_AWS_PROFILE) aws ecs update-service --region $(AWS_REGION) \
	  --cluster mpr-$(TF_ENV) --service $$s --force-new-deployment --query 'service.serviceName' --output text; done
	AWS_PROFILE=$(TF_AWS_PROFILE) aws ecs wait services-stable --region $(AWS_REGION) --cluster mpr-$(TF_ENV) --services api worker
	@echo "api and worker are stable"

web-deploy: ## Build the web app and publish it to S3 + CloudFront
	infra/scripts/web-deploy.sh

deploy: app-push ## Build, push and roll out a new version (images, task definitions, web)
	$(TFA) -chdir=$(TF_DIR) plan -out=tfplan
	$(call CONFIRM,Apply this plan?)
	$(TFA) -chdir=$(TF_DIR) apply tfplan
	infra/scripts/web-deploy.sh

app-status: ## What is deployed, the app URL, and the ECS services
	@$(DEPLOY_VARS) --show
	@$(TFA) -chdir=$(TF_DIR) output -raw app_url; echo
	@AWS_PROFILE=$(TF_AWS_PROFILE) aws ecs describe-services --region $(AWS_REGION) --cluster mpr-$(TF_ENV) \
	  --services api worker --query 'services[].[serviceName,status,runningCount,desiredCount]' --output table 2>/dev/null || true
