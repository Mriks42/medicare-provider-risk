# Costs

Measured costs of running Medicare Provider Risk, with the estimates they replace. Prices are
us-east-2. AWS figures come from Cost Explorer (usage before credits); Snowflake figures from the
run log (`MPR.OPS.PIPELINE_RUNS`) and the warehouse metering; Claude figures from `app.llm_calls`.

## In one table

| | While the app is up | While the app is down | Notes |
|---|---:|---:|---|
| AWS, data foundation (lake, images, pipeline secrets, Terraform state) | about $1/month | about $1/month | Measured: $0.45 for 2026-12-01 to 12-22, the build month included |
| AWS, monthly pipeline run (Fargate 2 vCPU / 12 GB, about 15 min) | about $0.03/run | about $0.03/run | M5: 30.9 min with a re-score, under $0.10 |
| AWS, the app | **about $1.30/day (about $40/month)** | **about $2/month** | Estimate below; Cost Explorer shows the measured day a day later |
| AWS, the app after `make app-destroy` | | $0 | |
| Snowflake, monthly pipeline run | 0.25–0.33 credits | 0.25–0.33 credits | About $0.75–1 at the Enterprise on-demand price (about $3/credit) |
| Snowflake, Ask the data | about 0.017 credits/question | | Each question resumes the agent warehouse for at least 60 s |
| Claude API (`claude-haiku-5-5`) | about $0.0005/question, $0.0017/brief | | $0.10 / $0.50 per million input / output tokens |

Who pays: the AWS account runs on the Free plan with $119.63 of credits (checked 2026-12-21),
which cover everything above until they run out or the plan ends on 2027-06-15. Snowflake runs
on the Enterprise trial ($400 of credits) until about 2027-01-28. Claude is pay-as-you-go on the
owner's Console balance.

## AWS

### Measured, December 2026 (to 2026-12-22, before the app went up)

| Service | Usage | What it is |
|---|---:|---|
| Secrets Manager | $0.20 | Snowflake pipeline and agent keys ($0.40/secret-month, prorated) |
| S3 | $0.18 | The lake (raw CMS and LEIE files, Parquet, serving exports), requests from the pipeline runs |
| ECS (Fargate) | $0.05 | The pipeline test runs in M5 |
| Cost Explorer | $0.01 | API queries for this document |
| ECR | $0.01 | Pipeline images |
| VPC | < $0.01 | The pipeline task's public IPv4 address while it runs |
| **Total** | **$0.45** | All covered by credits; September to November: $0 |

### The app (M8), estimate

| Item | Per month while up |
|---|---:|
| RDS PostgreSQL 17, db.t4g.micro, single-AZ ($0.016/hour) | $11.68 |
| RDS storage, 20 GB gp3 ($0.115/GB-month) | $2.30 |
| API task, Fargate ARM64 0.25 vCPU / 0.5 GB | $7.21 |
| Worker task, Fargate ARM64 0.25 vCPU / 1 GB | $8.51 |
| Public IPv4 for the two tasks ($0.005/hour each) | $7.30 |
| Cloud Map service + Route 53 private zone | $0.60 |
| Secrets Manager: 3 app secrets | $1.20 |
| CloudWatch logs and alarms, ECR images | about $1 |
| API Gateway HTTP API, VPC Link, CloudFront (free tier: 1 TB, 10 M requests) | about $0 |
| **Total** | **about $40 (about $1.30/day)** |

Billing is by the hour (Fargate and RDS by the second), so a 3-day demo costs about $4. One
exception: the Route 53 private zone is $0.50 for any month in which it exists for more than 12
hours, so each `app-up` adds $0.50 once per month.

While down (`make app-down`): the 3 secrets ($1.20), the final database snapshot (about 5 GB at
$0.095/GB-month, at most $0.50) and the api/worker images (about $0.20). `make app-destroy` removes
those too.

Choices that keep it cheap: no NAT gateway (tasks in public subnets with public IPs, inbound only
from the VPC Link), no load balancer (API Gateway HTTP API through a VPC Link to Cloud Map, against
about $28/month for the ALB-based option), ARM64 Fargate (20% less than x86), a single-AZ micro
database, and an app that is up only for demos.

## Snowflake

| Milestones | Credits | What used them |
|---|---:|---|
| M1–M4 | about 3.2 | Ingest, clean layer and NPI matching (the largest single item: about 1.3 in M2, mostly flushing the NPI Registry cache during a 90-minute run), features and labels, loading all years and training |
| M5–M7 | about 2.2 | Scoring, monitoring, serving exports, the container runs, `guidance_job`, Ask the data and its evaluation |
| **Total to M8** | **about 5.4** | About $16 of the $400 trial |

A monthly run uses 0.25–0.33 credits. The resource monitor `MPR_MONTHLY_RM` (40 credits a month,
notify at 75%, suspend at 100%) is the hard ceiling. Most of an Ask-the-data question's cost is the
warehouse's 60-second minimum on resume and its 60-second auto-suspend, not the query itself.

After the trial: Snowflake pay-as-you-go (about $1 a month for the pipeline) keeps everything
working; without Snowflake, the app still works from Postgres except Ask the data, and the
monthly refresh stops.

## Claude API

| What | Spend |
|---|---:|
| M7 evaluation: 50 Ask-the-data questions | $0.026 |
| M7 evaluation: 30 provider briefs with planted errors | $0.050 |
| App use (41 calls) | $0.030 |
| **Total** | **about $0.11** |

Every call is logged in `app.llm_calls` (tokens, cost, latency) and summed on the Data health page.
Each user has a daily cap on AI jobs.
