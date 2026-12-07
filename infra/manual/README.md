# Manual setup (no Terraform)

The same resources as `infra/terraform/*`, created by hand: one SQL script, one bucket, one IAM role.
Use this if you just want to run the pipeline; Terraform is the production path (ADR 0008, 0020).

Replace `<BUCKET>` (globally unique, e.g. `prod-grover-operational-events-<account-id>`) and `<AWS_ACCOUNT_ID>`
everywhere below. Region: the one your Snowflake account runs in (e.g. `eu-central-1`).

## 1. Bucket
```bash
aws s3api create-bucket --bucket <BUCKET> --region eu-central-1 \
  --create-bucket-configuration LocationConstraint=eu-central-1
aws s3api put-public-access-block --bucket <BUCKET> --public-access-block-configuration \
  BlockPublicAcls=true,IgnorePublicAcls=true,BlockPublicPolicy=true,RestrictPublicBuckets=true
```

## 2. Snowflake (as ACCOUNTADMIN)
Generate Airflow's key pair, then fill the placeholders in [`snowflake_setup.sql`](snowflake_setup.sql) and run
it in a Snowsight worksheet:
```bash
mkdir -p .secrets && chmod 700 .secrets
openssl genrsa 2048 | openssl pkcs8 -topk8 -nocrypt -out .secrets/airflow_svc_rsa_key.p8
openssl rsa -in .secrets/airflow_svc_rsa_key.p8 -pubout -out .secrets/airflow_svc_rsa_key.pub
grep -v -- '-----' .secrets/airflow_svc_rsa_key.pub | tr -d '\n'     # -> <AIRFLOW_PUBLIC_KEY>
```
The last statement (`DESC INTEGRATION`) prints `STORAGE_AWS_IAM_USER_ARN` and `STORAGE_AWS_EXTERNAL_ID`.

## 3. IAM role Snowflake assumes (read-only on `events/`)
Put those two values into [`trust-policy.json`](trust-policy.json) and the bucket name into
[`read-policy.json`](read-policy.json), then:
```bash
aws iam create-role --role-name grover-snowflake-s3-read \
  --assume-role-policy-document file://infra/manual/trust-policy.json
aws iam put-role-policy --role-name grover-snowflake-s3-read --policy-name read-events \
  --policy-document file://infra/manual/read-policy.json
```

## 4. Check
In Snowsight: `USE ROLE GROVER_RAW_LOADER;` then the probe in the main README's verification section, or simply
run the DAG — its first task creates the stage and its second lists the day's files through the integration.
