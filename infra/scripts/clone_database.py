"""Create or refresh a developer's zero-copy clone of the raw database (ADR 0018).

    uv run python infra/scripts/clone_database.py --source GROVER_RAW --prefix DEV_IO
    # -> DEV_IO_GROVER_RAW, owned by GROVER_RAW_DEVELOPER

Runs as SYSADMIN via the TERRAFORM_SVC key-pair service user (ADR 0019).
Connection from env (.env via Taskfile): SNOWFLAKE_ORGANIZATION_NAME, SNOWFLAKE_ACCOUNT_NAME;
optional SNOWFLAKE_AUTOMATION_USER (default TERRAFORM_SVC) and
SNOWFLAKE_AUTOMATION_KEY_PATH (default .secrets/terraform_svc_rsa_key.p8).

Steps, and why:
  1. CREATE OR REPLACE DATABASE <clone> CLONE <source>
     metadata-only: seconds, no storage cost until the data diverges.
  2. Drop pipes in the clone
     a cloned pipe watches the same S3 path and would ingest production files into dev.
  3. Hand ownership of the clone and everything in it to the developer role (REVOKE CURRENT GRANTS)
     child objects keep their source grants when cloned (i.e. production roles); this removes them.
  4. Revoke future grants copied from the source schemas.
  5. Short Time Travel on the clone (it is disposable).
Note: COPY INTO load metadata is not cloned, so COPY in the clone may re-load files the source
already loaded.
"""

from __future__ import annotations

import argparse
import os
import sys

import snowflake.connector

OBJECT_TYPES = ("TABLES", "VIEWS", "STAGES", "FILE FORMATS", "SEQUENCES", "STREAMS", "TASKS")


def _q(identifier: str) -> str:
    if not identifier.replace("_", "").isalnum():
        raise ValueError(f"unexpected identifier: {identifier!r}")
    return identifier.upper()


def connect() -> snowflake.connector.SnowflakeConnection:
    missing = [
        k
        for k in ("SNOWFLAKE_ORGANIZATION_NAME", "SNOWFLAKE_ACCOUNT_NAME")
        if not os.environ.get(k)
    ]
    if missing:
        sys.exit(f"missing env vars: {', '.join(missing)} (set them in .env)")
    return snowflake.connector.connect(
        account=f"{os.environ['SNOWFLAKE_ORGANIZATION_NAME']}-{os.environ['SNOWFLAKE_ACCOUNT_NAME']}",
        user=os.environ.get("SNOWFLAKE_AUTOMATION_USER", "TERRAFORM_SVC"),
        authenticator="SNOWFLAKE_JWT",
        private_key_file=os.environ.get(
            "SNOWFLAKE_AUTOMATION_KEY_PATH", ".secrets/terraform_svc_rsa_key.p8"
        ),
        role="SYSADMIN",
    )


def run(cur: snowflake.connector.cursor.SnowflakeCursor, sql: str) -> list[dict]:
    print(f"  > {sql}")
    cur.execute(sql)
    cols = [c[0].lower() for c in cur.description or []]
    return [dict(zip(cols, row, strict=True)) for row in cur.fetchall()] if cols else []


def clone(source: str, prefix: str, retention_days: int) -> None:
    target, role = f"{prefix}_{source}", f"{source}_DEVELOPER"
    with connect() as conn, conn.cursor() as cur:
        run(cur, f"CREATE OR REPLACE DATABASE {target} CLONE {source}")
        run(
            cur,
            f"ALTER DATABASE {target} SET DATA_RETENTION_TIME_IN_DAYS = {retention_days} "
            f"COMMENT = 'Zero-copy clone of {source} for {prefix} (task sf:clone). Disposable.'",
        )

        for pipe in run(cur, f"SHOW PIPES IN DATABASE {target}"):
            run(cur, f'DROP PIPE {target}."{pipe["schema_name"]}"."{pipe["name"]}"')

        schemas = [
            s["name"]
            for s in run(cur, f"SHOW SCHEMAS IN DATABASE {target}")
            if s["name"] != "INFORMATION_SCHEMA"
        ]
        for schema in schemas:
            fq = f'{target}."{schema}"'
            for grant in run(cur, f"SHOW FUTURE GRANTS IN SCHEMA {fq}"):
                plural = grant["grant_on"].replace("_", " ") + "S"
                run(
                    cur,
                    f"REVOKE {grant['privilege']} ON FUTURE {plural} IN SCHEMA {fq} "
                    f"FROM ROLE {grant['grantee_name']}",
                )
            for object_type in OBJECT_TYPES:
                run(
                    cur,
                    f"GRANT OWNERSHIP ON ALL {object_type} IN SCHEMA {fq} "
                    f"TO ROLE {role} REVOKE CURRENT GRANTS",
                )
            run(cur, f"GRANT OWNERSHIP ON SCHEMA {fq} TO ROLE {role} REVOKE CURRENT GRANTS")
        run(cur, f"GRANT OWNERSHIP ON DATABASE {target} TO ROLE {role} REVOKE CURRENT GRANTS")

        print(f"\n{target} is ready, owned by {role}. Remaining grants:")
        for g in run(cur, f"SHOW GRANTS ON DATABASE {target}"):
            print(f"  {g['privilege']:<10} -> {g['grantee_name']}")


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--source", default="GROVER_RAW")
    p.add_argument("--prefix", required=True, help="e.g. DEV_IO -> DEV_IO_GROVER_RAW")
    p.add_argument("--retention-days", type=int, default=1)
    a = p.parse_args()
    clone(_q(a.source), _q(a.prefix), a.retention_days)


if __name__ == "__main__":
    main()
