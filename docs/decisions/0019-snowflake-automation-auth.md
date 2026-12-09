# 0019 — Snowflake automation authenticates with key pairs

- **Status:** Accepted (supersedes the "browser SSO for Terraform" choice)
- **Date:** 2026-12-07

## Context
The first plan used browser SSO (`EXTERNALBROWSER`) so no secret would live on disk. On a fresh trial account it
fails with `390190: There was an error related to the SAML Identity Provider account parameter` — browser SSO
requires a configured SAML identity provider (Okta, Entra ID, …), which a trial account doesn't have. Password
logins are not an option either: Snowflake blocks single-factor password sign-ins for human users.

## Options considered
1. **Configure SAML SSO** — right for a company account (Grover would have Okta/Entra), overkill for a trial.
2. **Password + MFA (`USERNAME_PASSWORD_MFA`)** — interactive prompt per run; can't be automated.
3. **Key pair on a dedicated service user** — Snowflake's recommended method for automation; non-interactive,
   works identically on a laptop, in CI and in Airflow.

## Decision
Option 3, for both automation identities:

| User (`TYPE = SERVICE`) | Used by | Roles | Created by |
|---|---|---|---|
| `TERRAFORM_SVC` | Terraform (and dev clones, ADR 0018, designed) | `SYSADMIN`, `SECURITYADMIN` | one-time bootstrap SQL by a human ACCOUNTADMIN (`task sf:bootstrap-sql`) |
| `GROVER_AIRFLOW_SVC` | Airflow | `GROVER_RAW_LOADER` | Terraform |

- Keys: RSA 2048, generated locally by `task sf:keygen` into `.secrets/` (git-ignored, `chmod 600`); only public
  keys are sent to Snowflake.
- The human admin's own login keeps MFA and is never used by automation; it only receives the developer role.
- Bootstrap is the single manual step: something must create the first identity Terraform can use.

## Consequences
- Private keys on disk are secrets — in shared environments they live in a secrets manager (AWS Secrets Manager
  for MWAA, GitHub Actions secrets for CI), and keys are rotated via the second key slot (`RSA_PUBLIC_KEY_2`).
- `TERRAFORM_SVC` holds `SECURITYADMIN`; in production it would be restricted by a network policy to CI runners.
