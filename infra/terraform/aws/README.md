# AWS — S3 landing bucket

Creates the bucket named by `S3_BUCKET` in `.env` (suggested: `<env>-grover-operational-events-<account id>`) in `eu-central-1`: private, encrypted, versioned, TLS-only
(ADR 0020). The IAM role Snowflake uses lives in `../s3_integration`.

## One-time: stop using root, set up SSO (IAM Identity Center)

As root in the AWS console (enable MFA on root first if you haven't):

1. **IAM Identity Center** → *Enable*. It lives in **one** region per account; if the console says it is
   "currently configured in" another region (e.g. US East N. Virginia), switch there — that's fine, it only
   affects where you sign in, not where the bucket lives.
2. **Users** → *Add user* — your name + e-mail; accept the invitation e-mail and set a password + MFA.
3. **Permission sets** → *Create* → *Predefined* → `AdministratorAccess` (session duration e.g. 8 h).
4. **AWS accounts** → select the workload account(s) (here `prod-data-platform`, `dev-data-platform`; never deploy
   into the management account) → *Assign users or groups* → your user + `AdministratorAccess`.
5. **Settings** → copy the *AWS access portal URL* (`https://d-xxxxxxxxxx.awsapps.com/start`).

On your laptop:

```bash
aws configure sso
#   SSO session name: grover
#   SSO start URL:    <portal URL from step 5>
#   SSO region:       the region where Identity Center is enabled (e.g. us-east-1)
#   scopes:           (default)
#   -> pick prod-data-platform + AdministratorAccess, CLI default region eu-central-1, profile name: grover-prod
#   (repeat for dev-data-platform -> profile grover-dev; `aws configure sso` reuses the 'grover' session)
aws sso login --profile grover-prod
aws sts get-caller-identity --profile grover-prod    # shows your SSO role, not root
```

Then set `AWS_PROFILE=grover-prod` in `.env`. Sessions expire; rerun `aws sso login` when tasks say so.

## Deploy

```bash
task aws:plan
task aws:apply
```
