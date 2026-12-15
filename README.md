# Medicare Provider Risk

Ranks Medicare providers by fraud risk using public US government data, so investigators can decide where to look first.

> **Prioritization, not a fraud verdict.** A high score means a provider's billing pattern resembles providers who were later excluded for fraud-related reasons. It is not evidence of wrongdoing, and nobody should be treated as a fraudster because of a score.

## Status

Milestone M0: research and planning. No infrastructure has been created yet.

- Plan, source research, label design and cost estimates: [docs/PLAN.md](docs/PLAN.md)
- Snowflake setup script (you run it as admin): [infra/snowflake/setup.sql](infra/snowflake/setup.sql)
- Terraform skeleton: [infra/terraform/](infra/terraform/)

## Data sources (official only)

- CMS Medicare Physician & Other Practitioners, by Provider (data.cms.gov), 2013–2024
- HHS-OIG List of Excluded Individuals/Entities (LEIE), monthly
- CMS NPPES NPI Registry API, for matching exclusions without an NPI
- HHS-OIG Special Fraud Alerts and compliance guidance, for cited AI briefs

The full README (architecture, how to run locally and deploy, results, limitations) arrives in M8.
