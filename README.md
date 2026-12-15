# Medicare Provider Risk

Ranks Medicare providers by fraud risk using public US government data, so investigators can decide where to look first.

> **Prioritization, not a fraud verdict.** A high score means a provider's billing pattern resembles providers who were later excluded for fraud-related reasons. It is not evidence of wrongdoing, and nobody should be treated as a fraudster because of a score.

## Status

M1 done (data foundation). The AWS data foundation is live (S3 lake, ECR, IAM, Secrets Manager, budget), and CMS 2021–2023 plus the LEIE (with 23 months of supplements) are archived in S3 and loaded into Snowflake RAW, with row counts verified against the sources. Next: M2, the dbt clean layer and LEIE→NPI matching.

- Current status and next steps: [docs/STATUS.md](docs/STATUS.md)
- Original brief: [docs/BRIEF.md](docs/BRIEF.md)
- Plan, source research, label design and cost estimates: [docs/PLAN.md](docs/PLAN.md)
- Snowflake setup script (you run it as admin): [infra/snowflake/setup.sql](infra/snowflake/setup.sql)
- Terraform skeleton: [infra/terraform/](infra/terraform/)

## Data sources (official only)

- CMS Medicare Physician & Other Practitioners, by Provider (data.cms.gov), 2013–2024
- HHS-OIG List of Excluded Individuals/Entities (LEIE), monthly
- CMS NPPES NPI Registry API, for matching exclusions without an NPI
- HHS-OIG Special Fraud Alerts and compliance guidance, for cited AI briefs

The full README (architecture, how to run locally and deploy, results, limitations) arrives in M8.
