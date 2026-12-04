"""R2 (S3-compatible) access for the read-only source bucket and the project bucket.

All data lives in R2; nothing is written to local disk.
"""

import io

import boto3
import polars as pl
from botocore.exceptions import ClientError

from cfb_epa.config import R2Settings

_NOT_FOUND_CODES = {"404", "NoSuchKey", "NotFound"}


def _make_client(settings: R2Settings):
    return boto3.client(
        "s3",
        endpoint_url=settings.endpoint,
        aws_access_key_id=settings.access_key,
        aws_secret_access_key=settings.secret_key,
        region_name="auto",
    )


class _Bucket:
    """Shared read operations; holds the client privately."""

    def __init__(self, settings: R2Settings, client=None) -> None:
        self._bucket = settings.bucket
        self._client = client if client is not None else _make_client(settings)

    @classmethod
    def from_settings(cls, settings: R2Settings):
        return cls(settings)

    def get(self, key: str) -> bytes:
        return self._client.get_object(Bucket=self._bucket, Key=key)["Body"].read()

    def list(self, prefix: str) -> list[str]:
        paginator = self._client.get_paginator("list_objects_v2")
        return [
            obj["Key"]
            for page in paginator.paginate(Bucket=self._bucket, Prefix=prefix)
            for obj in page.get("Contents", [])
        ]


class SourceStore(_Bucket):
    """Read-only view of the source bucket (cfb-model-data).

    Read-only by construction: only ``get`` and ``list`` are exposed and the
    boto client is private. There is deliberately no write path.
    """


class ProjectStore(_Bucket):
    """Read/write access to the project bucket (cfb-epa)."""

    def put(self, key: str, data: bytes) -> None:
        self._client.put_object(Bucket=self._bucket, Key=key, Body=data)

    def exists(self, key: str) -> bool:
        try:
            self._client.head_object(Bucket=self._bucket, Key=key)
        except ClientError as exc:
            if exc.response.get("Error", {}).get("Code") in _NOT_FOUND_CODES:
                return False
            raise
        return True

    def get_parquet(self, key: str) -> pl.DataFrame:
        return pl.read_parquet(io.BytesIO(self.get(key)))

    def put_parquet(self, key: str, df: pl.DataFrame) -> None:
        buffer = io.BytesIO()
        df.write_parquet(buffer)
        self.put(key, buffer.getvalue())
