import io

import polars as pl
import pytest
from botocore.exceptions import ClientError

from cfb_epa.config import R2Settings
from cfb_epa.storage import ProjectStore, SourceStore

SETTINGS = R2Settings(
    bucket="test-bucket",
    account_id="acct",
    access_key="ak",
    secret_key="sk",
    endpoint="https://example.invalid",
)


def _client_error(code: str) -> ClientError:
    return ClientError({"Error": {"Code": code}}, "HeadObject")


class FakeS3:
    """In-memory stand-in for the boto3 S3 client methods the stores use."""

    def __init__(self, objects: dict[str, bytes] | None = None, page_size: int = 2):
        self.objects = dict(objects or {})
        self.page_size = page_size
        self.head_error: ClientError | None = None

    def get_object(self, Bucket, Key):  # noqa: N803
        if Key not in self.objects:
            raise _client_error("NoSuchKey")
        return {"Body": io.BytesIO(self.objects[Key])}

    def put_object(self, Bucket, Key, Body):  # noqa: N803
        self.objects[Key] = Body

    def head_object(self, Bucket, Key):  # noqa: N803
        if self.head_error is not None:
            raise self.head_error
        if Key not in self.objects:
            raise _client_error("404")
        return {}

    def get_paginator(self, name):
        assert name == "list_objects_v2"
        return self

    def paginate(self, Bucket, Prefix):  # noqa: N803
        keys = sorted(k for k in self.objects if k.startswith(Prefix))
        for i in range(0, len(keys), self.page_size):
            yield {"Contents": [{"Key": k} for k in keys[i : i + self.page_size]]}


def test_source_store_exposes_no_write_path():
    store = SourceStore(SETTINGS, client=FakeS3())

    public = {name for name in dir(store) if not name.startswith("_")}

    assert public == {"get", "list", "from_settings"}
    for name in ("put", "put_object", "upload", "write", "delete", "put_parquet"):
        assert not hasattr(store, name)


def test_source_store_get_and_list_paginate_all_keys():
    fake = FakeS3({"a/1": b"x", "a/2": b"y", "a/3": b"z", "b/1": b"w"})
    store = SourceStore(SETTINGS, client=fake)

    keys = store.list("a/")
    data = store.get("a/2")

    assert keys == ["a/1", "a/2", "a/3"]
    assert data == b"y"


def test_project_store_parquet_round_trip_preserves_frame():
    store = ProjectStore(SETTINGS, client=FakeS3())
    df = pl.DataFrame({"x": [1, 2], "s": [{"a": 1}, {"a": 2}]})

    store.put_parquet("k/part.parquet", df)
    result = store.get_parquet("k/part.parquet")

    assert result.equals(df)


def test_project_store_exists_reflects_presence():
    store = ProjectStore(SETTINGS, client=FakeS3({"present": b"1"}))

    assert store.exists("present") is True
    assert store.exists("absent") is False


def test_project_store_exists_reraises_non_404_errors():
    fake = FakeS3()
    fake.head_error = _client_error("403")
    store = ProjectStore(SETTINGS, client=fake)

    with pytest.raises(ClientError):
        store.exists("anything")
