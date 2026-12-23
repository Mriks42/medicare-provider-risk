# Medicare Provider Risk

Data + ML platform (AWS, Snowflake, Dagster, dbt) that ranks Medicare providers by fraud risk for investigators. It is a prioritization tool, **not a fraud verdict**, and that statement appears everywhere: README, app, model card.

## Start here
1. [docs/STATUS.md](docs/STATUS.md): current state, deviations, and the exact next steps. **Read this first.**
2. [docs/BRIEF.md](docs/BRIEF.md): the owner's original requirements and milestones M0–M8.
3. [docs/PLAN.md](docs/PLAN.md): research, design, label definition, cost estimates.

## Rules from the owner
- Work milestone by milestone, and **stop at each checkpoint** for an explicit go-ahead.
- Use one branch per milestone (`m<N>-<topic>`), small commits, and **never push**.
- Before any `terraform apply` that creates hourly-billed resources (RDS, ECS services, CloudFront, load balancers, API Gateway with traffic), show the plan and monthly cost and wait for OK.
- Code never uses ACCOUNTADMIN. The owner runs admin SQL in Snowsight.
- Keep secrets out of code, images, Terraform state outputs and logs. Use `.env` locally and Secrets Manager in AWS.
- Use official data sources only, and discover URLs from catalogs at run time.

## Commands
- `make setup`: `uv sync` (Python 3.12, single `uv.lock`)
- `make test`, `make lint`: pytest, ruff, mypy
- `make ingest-dev`: Dagster ingest of the dev years plus LEIE into S3 and Snowflake RAW. It's idempotent.
- `make clean-dev`: dbt clean layer → `npi_matching` (NPI Registry API, cached in S3 + Snowflake) → dbt. Fast when the cache is warm.
- `make dbt-ci`: dbt build on synthetic fixtures with dbt-duckdb. `make dbt-build`: dbt on Snowflake. `make dbt-parse` writes the manifest Dagster needs.
- `make guidance`: OIG guidance documents to the lake, passages and vectors to Snowflake, and the AGENT views (M7). `make export` then carries them to Postgres (pgvector).
- `make ai-eval`: the AI evaluation without an LLM; `make ai-eval PART="ask brief"` runs the LLM parts (needs `ANTHROPIC_API_KEY`). Writes `docs/ai_eval.md`.
- `make dagster-dev`: Dagster UI
- `make app-status`, `make app-up`, `make app-down`, `make deploy`, `make web-deploy` (M8): the app in AWS. Each plan is shown and confirmed before applying; `make app-destroy` removes what `app-down` keeps. See docs/RUNBOOK.md.
- `make tf-plan`, `make tf-apply`, `make tf-outputs`: Terraform for `infra/terraform/environments/dev`. These use AWS profile `mpr`.
- If AWS credentials expired, or EC2 answers `AuthFailure`: `aws login --profile mpr`, signed in to the project's account (the one holding the `mpr-tfstate-*` bucket; `aws sts get-caller-identity --profile mpr` shows it). The owner has more than one AWS sign-in: answer `y` to the overwrite prompt only when it names the project's account.

## Environment facts
- AWS `us-east-2`, a "projects" account. A managed RCP blocks outside principals, so Snowflake loads through an internal stage (see STATUS.md). The pipeline uses AWS profile `mpr-pipeline`.
- Snowflake region AWS_US_EAST_2, Enterprise trial until about 2027-01-28. Service users are `MPR_PIPELINE_SVC` and `MPR_AGENT_SVC`, with key pairs in `keys/` (git-ignored).
- Dagster assets and resources must not use `from __future__ import annotations`. Dagster needs real type annotations.
