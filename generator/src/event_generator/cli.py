"""CLI: every option can also be set through an environment variable (Docker-friendly).

docker run --rm --env-file .env <image>                       # S3_BUCKET + AWS_* from env
event-generator --bucket my-bucket --days 3 --seed 42
event-generator --output-dir ./out                            # local dry run, no AWS needed
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
from datetime import date
from pathlib import Path

from botocore.exceptions import BotoCoreError, ClientError

from event_generator.config import GeneratorConfig
from event_generator.generator import generate, summarize
from event_generator.writer import LocalSink, S3Sink, Sink, write_all

log = logging.getLogger("event_generator")


def _env(name: str, default: str | None = None) -> str | None:
    value = os.environ.get(name)
    return value if value not in (None, "") else default


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="event-generator",
        description="Write small (2-16 KB) NDJSON rental-lifecycle event files to S3, "
        "one dt=YYYY-MM-DD prefix per day.",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    p.add_argument("--bucket", default=_env("S3_BUCKET"), help="target bucket [env S3_BUCKET]")
    p.add_argument("--prefix", default=_env("S3_PREFIX", "events"), help="key prefix [S3_PREFIX]")
    p.add_argument("--days", type=int, default=int(_env("DAYS", "3") or 3), help="days [DAYS]")
    p.add_argument(
        "--end-date",
        type=date.fromisoformat,
        default=_env("END_DATE"),
        help="last day, YYYY-MM-DD (default: yesterday UTC) [END_DATE]",
    )
    p.add_argument(
        "--files-per-day-min",
        type=int,
        default=int(_env("FILES_PER_DAY_MIN", "20") or 20),
        help="[FILES_PER_DAY_MIN]",
    )
    p.add_argument(
        "--files-per-day-max",
        type=int,
        default=int(_env("FILES_PER_DAY_MAX", "60") or 60),
        help="[FILES_PER_DAY_MAX]",
    )
    p.add_argument(
        "--seed",
        type=int,
        default=_env("SEED"),
        help="RNG seed: same seed -> identical keys and content, so reruns overwrite instead of "
        "adding data [SEED]",
    )
    p.add_argument(
        "--malformed-rate", type=float, default=float(_env("MALFORMED_RATE", "0.01") or 0.01)
    )
    p.add_argument(
        "--duplicate-rate", type=float, default=float(_env("DUPLICATE_RATE", "0.02") or 0.02)
    )
    p.add_argument("--late-rate", type=float, default=float(_env("LATE_RATE", "0.03") or 0.03))
    p.add_argument(
        "--output-dir",
        type=Path,
        default=_env("OUTPUT_DIR"),
        help="write to a local directory instead of S3 [OUTPUT_DIR]",
    )
    return p


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.output_dir is None and not args.bucket:
        parser.error("set --bucket / S3_BUCKET (or --output-dir for a local run)")
    try:
        config = GeneratorConfig(
            days=args.days,
            end_date=args.end_date,  # argparse applies `type` to string defaults (env) too
            files_per_day_min=args.files_per_day_min,
            files_per_day_max=args.files_per_day_max,
            prefix=args.prefix.strip("/"),
            seed=int(args.seed) if args.seed is not None else None,
            malformed_rate=args.malformed_rate,
            duplicate_rate=args.duplicate_rate,
            late_rate=args.late_rate,
        )
    except ValueError as exc:
        parser.error(str(exc))

    sink: Sink = LocalSink(args.output_dir) if args.output_dir else S3Sink(args.bucket)
    try:
        sink.preflight()
        files = generate(config)
        log.info("writing %d files to %s/%s/", len(files), sink.describe(), config.prefix)
        write_all(sink, files)
    except (ClientError, BotoCoreError) as exc:
        log.error("S3 error: %s", exc)
        log.error("check S3_BUCKET, AWS credentials (AWS_ACCESS_KEY_ID/...) and AWS_DEFAULT_REGION")
        return 1

    for stats in summarize(files):
        log.info(
            "dt=%s  files=%d  lines=%d  bytes=%d", stats.day, stats.files, stats.lines, stats.bytes
        )
    log.info("done: %d files", len(files))
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
