-- =====================================================================
-- Medicare Provider Risk: Snowflake setup
--
-- Who runs this: you, in Snowsight, as ACCOUNTADMIN.
-- Application code never uses ACCOUNTADMIN; it connects as the two
-- service users created below.
--
--   PART A   Run now (M0). Warehouses, resource monitor, database,
--            schemas, roles, grants, service users.
--   CHECKS   Run one statement at a time after Part A and report the
--            results (region, edition, Cortex, VECTOR).
--   PART B   Run in M1, AFTER `terraform apply` has created the S3
--            bucket and the Snowflake IAM role. Storage integration,
--            stages and the AWS handshake.
--
-- Safe to re-run: objects use IF NOT EXISTS. The storage integration is
-- NEVER created with OR REPLACE (that would change its external ID and
-- break the AWS trust policy).
-- =====================================================================


-- =====================================================================
-- PART A: before you run it
--
-- 1. Generate two RSA key pairs on your laptop, from the repo root:
--
--      mkdir -p keys && chmod 700 keys
--      openssl genrsa 2048 | openssl pkcs8 -topk8 -inform PEM -out keys/mpr_pipeline_svc.p8 -nocrypt
--      openssl rsa -in keys/mpr_pipeline_svc.p8 -pubout -out keys/mpr_pipeline_svc.pub
--      openssl genrsa 2048 | openssl pkcs8 -topk8 -inform PEM -out keys/mpr_agent_svc.p8 -nocrypt
--      openssl rsa -in keys/mpr_agent_svc.p8 -pubout -out keys/mpr_agent_svc.pub
--      chmod 600 keys/*.p8
--
--    keys/ is git-ignored. In AWS, the private keys go to Secrets Manager (M1).
--
-- 2. Print each public key body without the BEGIN/END lines and newlines:
--
--      grep -v "PUBLIC KEY" keys/mpr_pipeline_svc.pub | tr -d '\n'; echo
--      grep -v "PUBLIC KEY" keys/mpr_agent_svc.pub | tr -d '\n'; echo
--
--    Paste them into the two ALTER USER statements in section A6.
--
-- 3. Optional: change the monthly credit quota in section A2 (default 40).
--
-- Then select all of Part A and run it.
-- =====================================================================

USE ROLE ACCOUNTADMIN;

-- ---------------------------------------------------------------------
-- A1. Warehouses: X-Small, suspend after 60 s idle, resume on demand
-- ---------------------------------------------------------------------
CREATE WAREHOUSE IF NOT EXISTS MPR_PIPELINE_WH
  WAREHOUSE_SIZE = XSMALL
  AUTO_SUSPEND = 60
  AUTO_RESUME = TRUE
  INITIALLY_SUSPENDED = TRUE
  STATEMENT_TIMEOUT_IN_SECONDS = 7200
  COMMENT = 'Medicare Provider Risk: pipeline (ingest, dbt, training set, scoring, export)';

CREATE WAREHOUSE IF NOT EXISTS MPR_AGENT_WH
  WAREHOUSE_SIZE = XSMALL
  AUTO_SUSPEND = 60
  AUTO_RESUME = TRUE
  INITIALLY_SUSPENDED = TRUE
  STATEMENT_TIMEOUT_IN_SECONDS = 30
  STATEMENT_QUEUED_TIMEOUT_IN_SECONDS = 60
  COMMENT = 'Medicare Provider Risk: Ask the data (read-only agent), 30 s statement timeout';

-- ---------------------------------------------------------------------
-- A2. Resource monitor: monthly quota, notify at 75%, suspend at 100%
--     Notifications go to account admins who have enabled email
--     notifications (Snowsight > your profile > Notifications).
-- ---------------------------------------------------------------------
CREATE RESOURCE MONITOR IF NOT EXISTS MPR_MONTHLY_RM
  WITH CREDIT_QUOTA = 40          -- EDIT HERE if you want a different monthly ceiling
  FREQUENCY = MONTHLY
  START_TIMESTAMP = IMMEDIATELY
  TRIGGERS
    ON 75 PERCENT DO NOTIFY
    ON 100 PERCENT DO SUSPEND
    ON 110 PERCENT DO SUSPEND_IMMEDIATE;

ALTER WAREHOUSE MPR_PIPELINE_WH SET RESOURCE_MONITOR = MPR_MONTHLY_RM;
ALTER WAREHOUSE MPR_AGENT_WH SET RESOURCE_MONITOR = MPR_MONTHLY_RM;

-- Optional account-wide safety net. It also covers COMPUTE_WH and anything you run
-- by hand in Snowsight. Uncomment to enable.
-- CREATE RESOURCE MONITOR IF NOT EXISTS ACCOUNT_SAFETY_RM
--   WITH CREDIT_QUOTA = 80 FREQUENCY = MONTHLY START_TIMESTAMP = IMMEDIATELY
--   TRIGGERS ON 75 PERCENT DO NOTIFY ON 100 PERCENT DO SUSPEND;
-- ALTER ACCOUNT SET RESOURCE_MONITOR = ACCOUNT_SAFETY_RM;

-- ---------------------------------------------------------------------
-- A3. Database and schemas
--     RAW       landed source data (COPY INTO from S3) + ingest manifest
--     CLEAN     typed, standardized provider-year tables (dbt)
--     FEATURES  model features, one row per provider-year (dbt)
--     ML        labels, training sets, scores, model metadata
--     SERVING   tables exported to Postgres for the app
--     AGENT     allow-listed views for "Ask the data" (the only schema AGENT_READER sees)
--     OPS       run log, credits per run, dbt test results, drift, live-check history
-- ---------------------------------------------------------------------
CREATE DATABASE IF NOT EXISTS MPR
  DATA_RETENTION_TIME_IN_DAYS = 1
  COMMENT = 'Medicare Provider Risk: prioritization, not a fraud verdict';

CREATE SCHEMA IF NOT EXISTS MPR.RAW;
CREATE SCHEMA IF NOT EXISTS MPR.CLEAN;
CREATE SCHEMA IF NOT EXISTS MPR.FEATURES;
CREATE SCHEMA IF NOT EXISTS MPR.ML;
CREATE SCHEMA IF NOT EXISTS MPR.SERVING;
CREATE SCHEMA IF NOT EXISTS MPR.AGENT;
CREATE SCHEMA IF NOT EXISTS MPR.OPS;

-- ---------------------------------------------------------------------
-- A4. Roles, attached under SYSADMIN so admins can manage what they create
-- ---------------------------------------------------------------------
CREATE ROLE IF NOT EXISTS PIPELINE_ROLE COMMENT = 'Medicare Provider Risk: read/write on database MPR';
CREATE ROLE IF NOT EXISTS APP_EXPORT    COMMENT = 'Medicare Provider Risk: read-only on MPR.SERVING';
CREATE ROLE IF NOT EXISTS AGENT_READER  COMMENT = 'Medicare Provider Risk: read-only on allow-listed views in MPR.AGENT';

GRANT ROLE PIPELINE_ROLE TO ROLE SYSADMIN;
GRANT ROLE APP_EXPORT    TO ROLE SYSADMIN;
GRANT ROLE AGENT_READER  TO ROLE SYSADMIN;

-- ---------------------------------------------------------------------
-- A5. Grants
-- ---------------------------------------------------------------------

-- PIPELINE_ROLE: read/write on the project database.
-- It owns every table and view it creates, so it needs no future grants of its own.
GRANT USAGE, MONITOR, CREATE SCHEMA ON DATABASE MPR TO ROLE PIPELINE_ROLE;
GRANT ALL PRIVILEGES ON SCHEMA MPR.RAW      TO ROLE PIPELINE_ROLE;
GRANT ALL PRIVILEGES ON SCHEMA MPR.CLEAN    TO ROLE PIPELINE_ROLE;
GRANT ALL PRIVILEGES ON SCHEMA MPR.FEATURES TO ROLE PIPELINE_ROLE;
GRANT ALL PRIVILEGES ON SCHEMA MPR.ML       TO ROLE PIPELINE_ROLE;
GRANT ALL PRIVILEGES ON SCHEMA MPR.SERVING  TO ROLE PIPELINE_ROLE;
GRANT ALL PRIVILEGES ON SCHEMA MPR.AGENT    TO ROLE PIPELINE_ROLE;
GRANT ALL PRIVILEGES ON SCHEMA MPR.OPS      TO ROLE PIPELINE_ROLE;
GRANT USAGE, OPERATE, MONITOR ON WAREHOUSE MPR_PIPELINE_WH TO ROLE PIPELINE_ROLE;
-- Lets the pipeline report agent credits on the data health page.
GRANT MONITOR ON WAREHOUSE MPR_AGENT_WH TO ROLE PIPELINE_ROLE;
-- Credits per pipeline run: read-only usage telemetry, no data access.
GRANT MONITOR USAGE ON ACCOUNT TO ROLE PIPELINE_ROLE;
GRANT DATABASE ROLE SNOWFLAKE.USAGE_VIEWER TO ROLE PIPELINE_ROLE;

-- APP_EXPORT: read-only on SERVING (used by the export step)
GRANT USAGE ON DATABASE MPR TO ROLE APP_EXPORT;
GRANT USAGE ON SCHEMA MPR.SERVING TO ROLE APP_EXPORT;
GRANT SELECT ON ALL TABLES    IN SCHEMA MPR.SERVING TO ROLE APP_EXPORT;
GRANT SELECT ON ALL VIEWS     IN SCHEMA MPR.SERVING TO ROLE APP_EXPORT;
GRANT SELECT ON FUTURE TABLES IN SCHEMA MPR.SERVING TO ROLE APP_EXPORT;
GRANT SELECT ON FUTURE VIEWS  IN SCHEMA MPR.SERVING TO ROLE APP_EXPORT;
GRANT USAGE ON WAREHOUSE MPR_PIPELINE_WH TO ROLE APP_EXPORT;

-- AGENT_READER: read-only on the allow-listed views in AGENT, and nothing else.
-- Views run with their owner's rights (PIPELINE_ROLE), so the agent never touches
-- the underlying tables directly. It has no CREATE, INSERT, UPDATE or DELETE privileges.
GRANT USAGE ON DATABASE MPR TO ROLE AGENT_READER;
GRANT USAGE ON SCHEMA MPR.AGENT TO ROLE AGENT_READER;
GRANT SELECT ON ALL VIEWS    IN SCHEMA MPR.AGENT TO ROLE AGENT_READER;
GRANT SELECT ON FUTURE VIEWS IN SCHEMA MPR.AGENT TO ROLE AGENT_READER;
GRANT USAGE ON WAREHOUSE MPR_AGENT_WH TO ROLE AGENT_READER;

-- ---------------------------------------------------------------------
-- A6. Service users: key-pair authentication only (TYPE = SERVICE has no password).
--     DEFAULT_SECONDARY_ROLES = () stops roles from silently combining in a session.
-- ---------------------------------------------------------------------
CREATE USER IF NOT EXISTS MPR_PIPELINE_SVC
  TYPE = SERVICE
  DEFAULT_ROLE = PIPELINE_ROLE
  DEFAULT_WAREHOUSE = MPR_PIPELINE_WH
  DEFAULT_NAMESPACE = MPR.RAW
  DEFAULT_SECONDARY_ROLES = ()
  COMMENT = 'Medicare Provider Risk: Dagster pipeline (local laptop and ECS Fargate task)';

GRANT ROLE PIPELINE_ROLE TO USER MPR_PIPELINE_SVC;
GRANT ROLE APP_EXPORT    TO USER MPR_PIPELINE_SVC;

CREATE USER IF NOT EXISTS MPR_AGENT_SVC
  TYPE = SERVICE
  DEFAULT_ROLE = AGENT_READER
  DEFAULT_WAREHOUSE = MPR_AGENT_WH
  DEFAULT_NAMESPACE = MPR.AGENT
  DEFAULT_SECONDARY_ROLES = ()
  STATEMENT_TIMEOUT_IN_SECONDS = 30
  COMMENT = 'Medicare Provider Risk: Ask the data worker (read-only)';

GRANT ROLE AGENT_READER TO USER MPR_AGENT_SVC;

-- Paste the public key bodies (see "before you run it", step 2).
-- If a placeholder is still here, Snowflake rejects the statement and the run stops,
-- so nothing is half-configured.
-- Key rotation: set RSA_PUBLIC_KEY_2 to the new key, switch the app over, then unset
-- RSA_PUBLIC_KEY. Full steps are in docs/RUNBOOK.md (M8).
ALTER USER MPR_PIPELINE_SVC SET RSA_PUBLIC_KEY = '<PASTE_PIPELINE_PUBLIC_KEY_BODY>';
ALTER USER MPR_AGENT_SVC    SET RSA_PUBLIC_KEY = '<PASTE_AGENT_PUBLIC_KEY_BODY>';

-- Optional: a network policy. Not used for now, because Fargate public IPs change
-- on every task run.

-- ---------------------------------------------------------------------
-- A7. Confirm what Part A created
-- ---------------------------------------------------------------------
SHOW WAREHOUSES LIKE 'MPR_%';
SHOW RESOURCE MONITORS LIKE 'MPR_%';
SHOW SCHEMAS IN DATABASE MPR;
SHOW GRANTS TO ROLE PIPELINE_ROLE;
SHOW GRANTS TO ROLE AGENT_READER;
SHOW PARAMETERS LIKE 'STATEMENT_TIMEOUT_IN_SECONDS' IN USER MPR_AGENT_SVC;
DESC USER MPR_PIPELINE_SVC;   -- RSA_PUBLIC_KEY_FP should start with SHA256:


-- =====================================================================
-- CHECKS: run one statement at a time and send me the results
-- =====================================================================
USE ROLE ACCOUNTADMIN;
USE WAREHOUSE MPR_PIPELINE_WH;

-- C1. Region. Expected: AWS_US_EAST_2.
SELECT CURRENT_REGION() AS region, CURRENT_ORGANIZATION_NAME() AS org, CURRENT_ACCOUNT_NAME() AS account;

-- C2. Edition. A data retention above 1 day is allowed only on Enterprise or higher.
--     Success means Enterprise. The error "exceeds maximum" means Standard.
--     The second statement puts the setting back.
ALTER DATABASE MPR SET DATA_RETENTION_TIME_IN_DAYS = 2;
ALTER DATABASE MPR SET DATA_RETENTION_TIME_IN_DAYS = 1;

-- C3. Cortex cross-region setting. AI_COMPLETE is not native in AWS_US_EAST_2 and
--     needs cross-region inference. This project does not depend on Cortex.
SHOW PARAMETERS LIKE 'CORTEX_ENABLED_CROSS_REGION' IN ACCOUNT;

-- C4. Optional Cortex test call (costs a fraction of a credit). An error here just
--     means Cortex is unavailable on this account. If the model name is retired,
--     try another model from the Cortex docs.
SELECT SNOWFLAKE.CORTEX.COMPLETE('llama3.1-8b', 'Reply with the single word OK.') AS cortex_reply;

-- C5. VECTOR type (used for the source-of-record copy of RAG embeddings).
SELECT [0.1, 0.2, 0.3]::VECTOR(FLOAT, 3) AS v;


-- =====================================================================
-- PART B: run in M1, after `terraform apply` (storage integration handshake)
--
-- STATUS (2026-12-14): run, but NOT USABLE on this AWS account. The account is an
-- AWS "projects" account, and its AWS-managed resource control policy
-- (DenyAnyoneOutsideMyOrgAndAWS) denies sts:* and s3:* to principals outside the AWS
-- organization, Snowflake's IAM user included. SYSTEM$VALIDATE_STORAGE_INTEGRATION
-- fails with "not authorized to perform: sts:AssumeRole". The pipeline therefore loads
-- through the internal stage MPR.RAW.LANDING_STAGE, which it creates itself (see
-- pipeline/src/mpr_pipeline/snowflake_load.py). Keep this part for an account with
-- advanced features, where that policy can be changed.
--
-- Why a handshake? Snowflake reads S3 by assuming an IAM role in your AWS
-- account. AWS has to trust a Snowflake-owned IAM user, and Snowflake has
-- to know which role to assume:
--
--   1. Terraform creates the IAM role  arn:aws:iam::<AWS_ACCOUNT_ID>:role/mpr-dev-snowflake-s3
--      with a temporary trust policy (it trusts no one useful yet).
--   2. B1 creates the storage integration that points at that role ARN.
--   3. B2 (DESC INTEGRATION) shows two values Snowflake generated:
--        STORAGE_AWS_IAM_USER_ARN   Snowflake's IAM user (one per Snowflake account)
--        STORAGE_AWS_EXTERNAL_ID    a shared secret-like ID for this integration
--   4. Put both in infra/terraform/environments/dev/terraform.tfvars:
--        snowflake_storage_aws_iam_user_arn = "<STORAGE_AWS_IAM_USER_ARN>"
--        snowflake_storage_external_id      = "<STORAGE_AWS_EXTERNAL_ID>"
--      then `make tf-plan` and `make tf-apply`. Terraform rewrites the role's
--      trust policy to allow only that user, with that external ID.
--   5. B3 creates the stages, and B4 proves that Snowflake can list, read and
--      write the bucket.
--
-- Replace <AWS_ACCOUNT_ID> and <LAKE_BUCKET> with the values from
-- `terraform output` (M1). Don't recreate the integration with OR REPLACE:
-- that generates a new external ID and breaks the trust until Terraform is
-- re-applied.
-- =====================================================================

-- B1. Storage integration (ACCOUNTADMIN only)
USE ROLE ACCOUNTADMIN;
CREATE STORAGE INTEGRATION IF NOT EXISTS MPR_S3_INT
  TYPE = EXTERNAL_STAGE
  STORAGE_PROVIDER = 'S3'
  ENABLED = TRUE
  STORAGE_AWS_ROLE_ARN = 'arn:aws:iam::<AWS_ACCOUNT_ID>:role/mpr-dev-snowflake-s3'
  STORAGE_ALLOWED_LOCATIONS = ('s3://<LAKE_BUCKET>/raw/', 's3://<LAKE_BUCKET>/serving/')
  COMMENT = 'Medicare Provider Risk: read raw/, read/write serving/';

-- B2. Copy STORAGE_AWS_IAM_USER_ARN and STORAGE_AWS_EXTERNAL_ID into terraform.tfvars,
--     then run `make tf-plan` and `make tf-apply`.
DESC INTEGRATION MPR_S3_INT;

-- B3. Stages, owned by PIPELINE_ROLE
GRANT USAGE ON INTEGRATION MPR_S3_INT TO ROLE PIPELINE_ROLE;

USE ROLE PIPELINE_ROLE;
USE WAREHOUSE MPR_PIPELINE_WH;

CREATE FILE FORMAT IF NOT EXISTS MPR.RAW.PARQUET_FF
  TYPE = PARQUET
  COMMENT = 'Parquet files written by the ingest assets';

CREATE STAGE IF NOT EXISTS MPR.RAW.S3_RAW_STAGE
  STORAGE_INTEGRATION = MPR_S3_INT
  URL = 's3://<LAKE_BUCKET>/raw/'
  FILE_FORMAT = MPR.RAW.PARQUET_FF
  COMMENT = 'Raw zone: s3://<bucket>/raw/<source>/<release>/';

CREATE STAGE IF NOT EXISTS MPR.SERVING.S3_SERVING_STAGE
  STORAGE_INTEGRATION = MPR_S3_INT
  URL = 's3://<LAKE_BUCKET>/serving/'
  FILE_FORMAT = (TYPE = PARQUET)
  COMMENT = 'Serving exports, loaded into Postgres';

GRANT USAGE ON STAGE MPR.SERVING.S3_SERVING_STAGE TO ROLE APP_EXPORT;

-- B4. Verify. Expected: "success": true for each action, then a listing
--     (it is empty until the first ingest).
USE ROLE ACCOUNTADMIN;
SELECT SYSTEM$VALIDATE_STORAGE_INTEGRATION('MPR_S3_INT', 's3://<LAKE_BUCKET>/serving/', 'validate_all.txt', 'all');
USE ROLE PIPELINE_ROLE;
LIST @MPR.RAW.S3_RAW_STAGE;
