"""Destinations for generated files: S3 (default) or a local directory (dry runs, debugging)."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol

import boto3

if TYPE_CHECKING:
    from event_generator.generator import GeneratedFile

CONTENT_TYPE = "application/x-ndjson"


class Sink(Protocol):
    def describe(self) -> str: ...
    def preflight(self) -> None: ...
    def write(self, file: GeneratedFile) -> None: ...


class S3Sink:
    def __init__(self, bucket: str, client: Any | None = None) -> None:
        self.bucket = bucket
        # Region, credentials, AWS_ENDPOINT_URL (LocalStack/MinIO): standard AWS config chain.
        self.client = client or boto3.client("s3")

    def describe(self) -> str:
        return f"s3://{self.bucket}"

    def preflight(self) -> None:
        """Fail fast with a clear error if the bucket is missing or credentials are wrong."""
        self.client.head_bucket(Bucket=self.bucket)

    def write(self, file: GeneratedFile) -> None:
        self.client.put_object(
            Bucket=self.bucket, Key=file.key, Body=file.body, ContentType=CONTENT_TYPE
        )


class LocalSink:
    def __init__(self, root: Path) -> None:
        self.root = root

    def describe(self) -> str:
        return str(self.root)

    def preflight(self) -> None:
        self.root.mkdir(parents=True, exist_ok=True)

    def write(self, file: GeneratedFile) -> None:
        path = self.root / file.key
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(file.body)


def write_all(sink: Sink, files: list[GeneratedFile], workers: int = 8) -> None:
    with ThreadPoolExecutor(max_workers=workers) as pool:
        # list() re-raises the first failure instead of swallowing it.
        list(pool.map(sink.write, files))
