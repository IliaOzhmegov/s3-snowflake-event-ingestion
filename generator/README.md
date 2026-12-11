# event-generator

Writes tens of small (2–16 KB) NDJSON files per day of device-rental lifecycle events into S3:

```
s3://<bucket>/<prefix>/dt=YYYY-MM-DD/<unpredictable-name>
```

Event contract: [docs/events.md](../docs/events.md). Design: [ADR 0015](../docs/decisions/0015-generator-design.md).

## Run (Docker)

```bash
# Credentials as env vars
docker run --rm \
  -e S3_BUCKET=my-bucket -e AWS_DEFAULT_REGION=eu-central-1 \
  -e AWS_ACCESS_KEY_ID=... -e AWS_SECRET_ACCESS_KEY=... \
  iliaozhmegovtech/grover-event-generator:latest

# ...or an AWS profile / SSO session from your machine
docker run --rm -v ~/.aws:/home/app/.aws:ro -e AWS_PROFILE=my-profile \
  -e S3_BUCKET=my-bucket iliaozhmegovtech/grover-event-generator:latest

# ...or everything from the repo's .env (keep the ~/.aws mount when .env uses an SSO profile)
docker run --rm --env-file .env -v ~/.aws:/home/app/.aws:ro \
  iliaozhmegovtech/grover-event-generator:latest
```

Needs only `s3:PutObject` on the prefix and `s3:ListBucket` (for the startup bucket check).

## Options

Every flag has an environment variable equivalent (flag wins). `--help` prints them all.

| Flag | Env | Default | Meaning |
|---|---|---|---|
| `--bucket` | `S3_BUCKET` | — (required) | target bucket |
| `--prefix` | `S3_PREFIX` | `events` | key prefix |
| `--days` | `DAYS` | `3` | number of days, ending at `--end-date` |
| `--end-date` | `END_DATE` | yesterday (UTC) | last generated day; the most recent *complete* day by default |
| `--files-per-day-min/max` | `FILES_PER_DAY_MIN/MAX` | `20` / `60` | file count per day is drawn from this range |
| `--seed` | `SEED` | random | same seed → identical keys and bytes → reruns overwrite instead of adding |
| `--malformed-rate` | `MALFORMED_RATE` | `0.01` | share of lines truncated into invalid JSON |
| `--duplicate-rate` | `DUPLICATE_RATE` | `0.02` | share of events delivered twice (same `event_id`) |
| `--late-rate` | `LATE_RATE` | `0.03` | share of events landing one day after their `event_ts` |
| `--output-dir` | `OUTPUT_DIR` | — | write to a local directory instead of S3 |

Exit codes: `0` ok, `1` S3 error (bucket/credentials), `2` invalid arguments.

## Develop

```bash
task gen:local -- --seed 1      # write to ./out, no AWS
task test -- generator/tests
task gen:build && task gen:run  # local image against S3 from .env
```
