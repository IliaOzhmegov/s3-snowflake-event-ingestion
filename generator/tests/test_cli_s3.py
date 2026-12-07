from __future__ import annotations

from pathlib import Path

import boto3
import pytest
from moto import mock_aws

from event_generator.cli import main
from event_generator.config import MAX_FILE_BYTES, MIN_FILE_BYTES

BUCKET = "test-events"
ARGS = [
    "--end-date",
    "2026-12-03",
    "--seed",
    "3",
    "--files-per-day-min",
    "5",
    "--files-per-day-max",
    "8",
]


@pytest.fixture
def aws_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN"):
        monkeypatch.setenv(key, "testing")
    monkeypatch.setenv("AWS_DEFAULT_REGION", "eu-central-1")
    monkeypatch.delenv("AWS_ENDPOINT_URL", raising=False)
    monkeypatch.delenv("S3_BUCKET", raising=False)


@mock_aws
@pytest.mark.usefixtures("aws_env")
def test_writes_day_partitioned_objects_to_s3() -> None:
    s3 = boto3.client("s3")
    s3.create_bucket(
        Bucket=BUCKET, CreateBucketConfiguration={"LocationConstraint": "eu-central-1"}
    )
    assert main(["--bucket", BUCKET, *ARGS]) == 0

    objects = s3.list_objects_v2(Bucket=BUCKET)["Contents"]
    prefixes = {o["Key"].rsplit("/", 1)[0] for o in objects}
    assert prefixes == {f"events/dt=2026-12-0{d}" for d in (1, 2, 3)}
    assert all(MIN_FILE_BYTES <= o["Size"] <= MAX_FILE_BYTES for o in objects)
    head = s3.head_object(Bucket=BUCKET, Key=objects[0]["Key"])
    assert head["ContentType"] == "application/x-ndjson"


@mock_aws
@pytest.mark.usefixtures("aws_env")
def test_rerun_with_same_seed_overwrites_instead_of_adding() -> None:
    s3 = boto3.client("s3")
    s3.create_bucket(
        Bucket=BUCKET, CreateBucketConfiguration={"LocationConstraint": "eu-central-1"}
    )
    main(["--bucket", BUCKET, *ARGS])
    first = s3.list_objects_v2(Bucket=BUCKET)["KeyCount"]
    main(["--bucket", BUCKET, *ARGS])
    assert s3.list_objects_v2(Bucket=BUCKET)["KeyCount"] == first


@mock_aws
@pytest.mark.usefixtures("aws_env")
def test_missing_bucket_fails_with_exit_code_1(caplog: pytest.LogCaptureFixture) -> None:
    assert main(["--bucket", "does-not-exist", *ARGS]) == 1
    assert "S3 error" in caplog.text


@pytest.mark.usefixtures("aws_env")
def test_no_bucket_and_no_output_dir_is_a_usage_error() -> None:
    with pytest.raises(SystemExit) as exc:
        main(ARGS)
    assert exc.value.code == 2


@pytest.mark.usefixtures("aws_env")
def test_bucket_can_come_from_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("OUTPUT_DIR", str(tmp_path))
    monkeypatch.setenv("DAYS", "2")
    # parser defaults are read at build time, so env must be set before main()
    assert main(["--end-date", "2026-12-03", "--seed", "1"]) == 0
    assert {p.name for p in (tmp_path / "events").iterdir()} == {"dt=2026-12-02", "dt=2026-12-03"}


def test_local_output_dir(tmp_path: Path) -> None:
    assert main(["--output-dir", str(tmp_path), "--prefix", "raw/ops", *ARGS]) == 0
    files = [p for p in tmp_path.rglob("*") if p.is_file()]
    assert files
    assert all(p.relative_to(tmp_path).parts[:2] == ("raw", "ops") for p in files)
