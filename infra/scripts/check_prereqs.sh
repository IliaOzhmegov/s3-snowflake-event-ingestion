#!/usr/bin/env bash
# `task doctor` (README, Check prerequisites): check that this machine can run the pipeline end to end. Read-only; changes nothing.
#   ./infra/scripts/check_prereqs.sh
set -uo pipefail

fail=0
ok()   { printf '  \033[32m✔\033[0m %s\n' "$1"; }
bad()  { printf '  \033[31m✘\033[0m %s\n' "$1"; fail=1; }
warn() { printf '  \033[33m!\033[0m %s\n' "$1"; }
has()  { command -v "$1" >/dev/null 2>&1; }

echo "Required"

if has docker; then
  if docker info >/dev/null 2>&1; then
    ok "Docker running ($(docker version --format '{{.Server.Version}}' 2>/dev/null))"
    mem=$(docker info --format '{{.MemTotal}}' 2>/dev/null || echo 0)
    gib=$(awk -v b="${mem:-0}" 'BEGIN { printf "%.1f", b / 1024 / 1024 / 1024 }')
    # A VM set to "4 GB" reports a bit less (kernel reserve), so accept >= 3.5 GiB.
    if [ "${mem:-0}" -ge $((35 * 1024 * 1024 * 1024 / 10)) ]; then
      ok "Docker memory: ${gib} GiB"
    else
      bad "Docker memory: ${gib} GiB - Airflow needs ~4 GB (raise it in Docker settings)"
    fi
  else
    bad "Docker installed but not running - start Docker Desktop / OrbStack"
  fi
  if docker compose version >/dev/null 2>&1; then
    ok "Docker Compose v2 ($(docker compose version --short 2>/dev/null))"
  else
    bad "Docker Compose v2 missing ('docker compose' command)"
  fi
else
  bad "Docker not installed - https://docs.docker.com/get-docker/"
fi

if (exec 3<>/dev/tcp/127.0.0.1/8080) 2>/dev/null; then
  bad "Port 8080 is in use - stop whatever listens there (an old Airflow stack: docker compose down)"
else
  ok "Port 8080 free"
fi

if has aws; then
  v=$(aws --version 2>&1 | awk '{print $1}' | cut -d/ -f2)
  case "$v" in
    2.*) ok "AWS CLI $v" ;;
    *) bad "AWS CLI $v - version 2 required" ;;
  esac
  if ident=$(aws sts get-caller-identity --query Arn --output text 2>/dev/null); then
    ok "AWS credentials work: $ident"
  else
    bad "AWS credentials missing/expired - set AWS_PROFILE (then 'aws sso login') or AWS_ACCESS_KEY_ID/..."
  fi
else
  bad "AWS CLI not installed - https://docs.aws.amazon.com/cli/latest/userguide/getting-started-install.html"
fi

if has task; then ok "Task $(task --version | awk '{print $NF}')"; else bad "Task not installed - see README, Install Task"; fi
if has terraform; then ok "Terraform $(terraform version | head -1 | awk '{print $2}')"; else bad "Terraform not installed - https://developer.hashicorp.com/terraform/install"; fi
if has openssl; then ok "openssl ($(openssl version | awk '{print $1, $2}'))"; else bad "openssl not installed"; fi

echo "Optional"
if has uv; then ok "uv $(uv --version | awk '{print $2}') (development, tests)"; else warn "uv not installed - only needed to run tests/lint"; fi

echo
if [ "$fail" -eq 0 ]; then
  printf '\033[32mAll required prerequisites are met.\033[0m\n'
else
  printf '\033[31mSome required prerequisites are missing (see ✘ above).\033[0m\n'
  exit 1
fi
