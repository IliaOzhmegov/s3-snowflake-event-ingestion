-- One-time bootstrap, run by a human ACCOUNTADMIN in a Snowsight worksheet (ADR 0019).
-- Creates the key-pair service user Terraform (and the clone script) authenticate as.
-- Generate with the real public key filled in:  task sf:bootstrap-sql
USE ROLE ACCOUNTADMIN;

CREATE USER IF NOT EXISTS TERRAFORM_SVC
    TYPE = SERVICE
    RSA_PUBLIC_KEY = '<PUBLIC_KEY>'
    DEFAULT_ROLE = SYSADMIN
    COMMENT = 'Terraform / platform automation (key pair). Bootstrapped manually, see ADR 0019.';

GRANT ROLE SYSADMIN TO USER TERRAFORM_SVC;
GRANT ROLE SECURITYADMIN TO USER TERRAFORM_SVC;

-- Storage integrations (S3 access) are account-level; by default only ACCOUNTADMIN may create them.
-- Delegate this one privilege so automation never needs ACCOUNTADMIN (ADR 0020).
-- Must run here, as ACCOUNTADMIN: SECURITYADMIN's MANAGE GRANTS is not enough for this global privilege
-- (tried from Terraform: "003102 Grant not executed: Insufficient privileges").
GRANT CREATE INTEGRATION ON ACCOUNT TO ROLE SYSADMIN;

-- Your own user NAME (may differ from your login e-mail): put it in .env as SNOWFLAKE_ADMIN_USER
SELECT CURRENT_USER() AS snowflake_admin_user;
