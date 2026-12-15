from __future__ import annotations

import os

import boto3
import pytest
from moto import mock_aws

from mpr_common.storage import LocalStorage, S3MultipartWriter, S3Storage

MIB = 1024 * 1024


def test_local_round_trip_and_listing(tmp_path):
    store = LocalStorage(tmp_path)
    store.write_bytes("raw/leie/release=2026-12-10/UPDATED.csv", b"a,b\n1,2\n")
    assert store.exists("raw/leie/release=2026-12-10/UPDATED.csv")
    assert store.read_bytes("raw/leie/release=2026-12-10/UPDATED.csv") == b"a,b\n1,2\n"
    assert store.list_keys("raw/leie") == ["raw/leie/release=2026-12-10/UPDATED.csv"]
    assert store.uri("raw/x").startswith("file://")


def test_local_write_is_atomic_on_error(tmp_path):
    store = LocalStorage(tmp_path)
    with pytest.raises(RuntimeError), store.open_write("raw/a/file.bin") as f:
        f.write(b"partial")
        raise RuntimeError("boom")
    assert not store.exists("raw/a/file.bin")
    assert store.list_keys("raw") == []


def test_local_rejects_keys_outside_root(tmp_path):
    with pytest.raises(ValueError):
        LocalStorage(tmp_path).write_bytes("../escape.txt", b"x")


@pytest.fixture
def s3():
    os.environ.setdefault("AWS_DEFAULT_REGION", "us-east-2")
    with mock_aws():
        client = boto3.client("s3", region_name="us-east-2")
        client.create_bucket(
            Bucket="lake", CreateBucketConfiguration={"LocationConstraint": "us-east-2"}
        )
        yield client


def test_s3_small_file_uses_single_put(s3):
    store = S3Storage("lake", s3, part_size=5 * MIB)
    store.write_bytes("raw/small.txt", b"hello", "text/plain")
    assert store.read_bytes("raw/small.txt") == b"hello"
    assert store.exists("raw/small.txt")
    assert not store.exists("raw/missing.txt")
    assert store.uri("raw/small.txt") == "s3://lake/raw/small.txt"


def test_s3_large_file_streams_in_parts(s3):
    store = S3Storage("lake", s3, part_size=5 * MIB)
    payload = os.urandom(11 * MIB + 123)
    with store.open_write("raw/big.bin") as f:
        for i in range(0, len(payload), 1 * MIB):
            f.write(payload[i : i + MIB])
        assert f.tell() == len(payload)
    assert store.read_bytes("raw/big.bin") == payload
    assert store.list_keys("raw/") == ["raw/big.bin"]


def test_s3_failed_write_leaves_nothing(s3):
    store = S3Storage("lake", s3, part_size=5 * MIB)
    with pytest.raises(RuntimeError), store.open_write("raw/broken.bin") as f:
        f.write(os.urandom(6 * MIB))  # forces a multipart upload to start
        raise RuntimeError("download failed halfway")
    assert not store.exists("raw/broken.bin")
    assert s3.list_multipart_uploads(Bucket="lake").get("Uploads", []) == []


def test_s3_writer_rejects_tiny_parts(s3):
    with pytest.raises(ValueError):
        S3MultipartWriter(s3, "lake", "k", part_size=1 * MIB)
