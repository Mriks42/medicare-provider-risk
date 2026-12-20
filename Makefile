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
	pipeline-image pipeline-push pipeline-run-local pipeline-run-aws pipeline-logs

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
	@git diff --quiet HEAD -- pipeline ml libs dbt pyproject.toml uv.lock || \
	  (echo "Uncommitted changes in the image sources: commit first (the tag is the commit)."; exit 1)
	@# --provenance/--sbom off: one image manifest per push. Attestations add untagged ECR entries
	@# that count toward the "keep the last 5" lifecycle rule and could expire a live image's parts.
	docker build --platform linux/arm64 --provenance=false --sbom=false -f pipeline/Dockerfile \
	  --build-arg GIT_SHA=$(IMAGE_TAG) -t $(LOCAL_IMAGE) .

pipeline-push: pipeline-image ## Push the image to ECR as mpr-dev/pipeline:<commit>
	infra/scripts/push-pipeline-image.sh $(LOCAL_IMAGE) $(IMAGE_TAG)

pipeline-run-local: ## Run the image locally against Snowflake + the lake (JOB=monthly_job)
	infra/scripts/run-pipeline-container.sh $(LOCAL_IMAGE) $(or $(JOB),monthly_job)

pipeline-run-aws: ## Start the pipeline task in AWS now (the same task EventBridge starts monthly)
	infra/scripts/run-pipeline-task.sh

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

tf-plan: ## Plan the environment, save it to tfplan (PIPELINE_TAG=<commit>: deploy that image)
	$(TFA) -chdir=$(TF_DIR) plan -out=tfplan $(if $(PIPELINE_TAG),-var pipeline_image_tag=$(PIPELINE_TAG))

tf-apply: ## Apply the saved plan (review the tf-plan output first)
	$(TFA) -chdir=$(TF_DIR) apply tfplan

tf-outputs: ## Show Terraform outputs (bucket, roles, ECR URLs)
	$(TFA) -chdir=$(TF_DIR) output

# ---------------------------------------------------------------------
# Always-on app (M8)
# ---------------------------------------------------------------------
app-up: ## Bring up the always-on app (arrives in M8)
	@echo "app-up arrives in M8: restore RDS from the latest snapshot, then apply with app_enabled=true."; exit 1

app-down: ## Tear down the always-on app to save money (arrives in M8)
	@echo "app-down arrives in M8: take a final RDS snapshot, then apply with app_enabled=false."; exit 1
