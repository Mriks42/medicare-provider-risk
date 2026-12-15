"""Storage abstraction: a local folder in development, S3 in AWS.

Keys are always forward-slash paths such as raw/leie/release=2026-12-10/UPDATED.parquet.
Writes are streamed (S3 multipart upload), so large files never need to fit on local disk.
"""

from __future__ import annotations

import io
import os
import tempfile
from abc import ABC, abstractmethod
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any, BinaryIO

from mpr_common.settings import Settings


class Storage(ABC):
    @abstractmethod
    def uri(self, key: str) -> str: ...

    @abstractmethod
    def exists(self, key: str) -> bool: ...

    @abstractmethod
    def open_write(self, key: str, content_type: str | None = None) -> Any:
        """Context manager yielding a writable binary file object. Nothing is visible until it exits cleanly."""

    @abstractmethod
    def read_bytes(self, key: str) -> bytes: ...

    @abstractmethod
    def list_keys(self, prefix: str) -> list[str]: ...

    def write_bytes(self, key: str, data: bytes, content_type: str | None = None) -> None:
        with self.open_write(key, content_type) as f:
            f.write(data)


class LocalStorage(Storage):
    def __init__(self, root: str | Path) -> None:
        self.root = Path(root).resolve()

    def _path(self, key: str) -> Path:
        path = (self.root / key).resolve()
        if self.root not in path.parents and path != self.root:
            raise ValueError(f"key escapes the storage root: {key}")
        return path

    def uri(self, key: str) -> str:
        return self._path(key).as_uri()

    def exists(self, key: str) -> bool:
        return self._path(key).exists()

    @contextmanager
    def open_write(self, key: str, content_type: str | None = None) -> Iterator[BinaryIO]:
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".part")
        try:
            with os.fdopen(fd, "wb") as f:
                yield f
            os.replace(tmp, path)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise

    def read_bytes(self, key: str) -> bytes:
        return self._path(key).read_bytes()

    def list_keys(self, prefix: str) -> list[str]:
        base = self._path(prefix) if prefix else self.root
        if base.is_file():
            return [prefix]
        if not base.exists():
            return []
        return sorted(
            p.relative_to(self.root).as_posix()
            for p in base.rglob("*")
            if p.is_file() and not p.name.endswith(".part")
        )


class S3MultipartWriter(io.RawIOBase):
    """Writable file object that streams to S3 with a multipart upload.

    Small files (under one part) are sent with a single PutObject. On abort() the
    multipart upload is cancelled, so a failed write leaves nothing behind.
    """

    def __init__(
        self,
        client: Any,
        bucket: str,
        key: str,
        *,
        content_type: str | None = None,
        part_size: int = 16 * 1024 * 1024,
    ) -> None:
        super().__init__()
        if part_size < 5 * 1024 * 1024:
            raise ValueError("S3 parts must be at least 5 MiB")
        self._client = client
        self._bucket = bucket
        self._key = key
        self._extra = {"ContentType": content_type} if content_type else {}
        self._part_size = part_size
        self._buf = bytearray()
        self._parts: list[dict[str, Any]] = []
        self._upload_id: str | None = None
        self._pos = 0
        self._aborted = False

    def writable(self) -> bool:
        return True

    def tell(self) -> int:
        return self._pos

    def write(self, b: Any) -> int:
        if self.closed:
            raise ValueError("write to a closed S3 writer")
        view = memoryview(b).cast("B")
        self._buf.extend(view)
        self._pos += view.nbytes
        while len(self._buf) >= self._part_size:
            self._upload_part(bytes(self._buf[: self._part_size]))
            del self._buf[: self._part_size]
        return view.nbytes

    def _upload_part(self, data: bytes) -> None:
        if self._upload_id is None:
            resp = self._client.create_multipart_upload(
                Bucket=self._bucket, Key=self._key, **self._extra
            )
            self._upload_id = resp["UploadId"]
        number = len(self._parts) + 1
        resp = self._client.upload_part(
            Bucket=self._bucket,
            Key=self._key,
            UploadId=self._upload_id,
            PartNumber=number,
            Body=data,
        )
        self._parts.append({"ETag": resp["ETag"], "PartNumber": number})

    def close(self) -> None:
        if self.closed:
            return
        try:
            if self._aborted:
                return
            if self._upload_id is None:
                self._client.put_object(
                    Bucket=self._bucket, Key=self._key, Body=bytes(self._buf), **self._extra
                )
            else:
                if self._buf:
                    self._upload_part(bytes(self._buf))
                self._client.complete_multipart_upload(
                    Bucket=self._bucket,
                    Key=self._key,
                    UploadId=self._upload_id,
                    MultipartUpload={"Parts": self._parts},
                )
        finally:
            self._buf = bytearray()
            super().close()

    def abort(self) -> None:
        self._aborted = True
        try:
            if self._upload_id is not None:
                self._client.abort_multipart_upload(
                    Bucket=self._bucket, Key=self._key, UploadId=self._upload_id
                )
        finally:
            self.close()


class S3Storage(Storage):
    def __init__(self, bucket: str, client: Any, *, part_size: int = 16 * 1024 * 1024) -> None:
        if not bucket:
            raise ValueError("S3 storage needs a bucket name (LAKE_BUCKET)")
        self.bucket = bucket
        self.client = client
        self.part_size = part_size

    def uri(self, key: str) -> str:
        return f"s3://{self.bucket}/{key}"

    def exists(self, key: str) -> bool:
        try:
            self.client.head_object(Bucket=self.bucket, Key=key)
            return True
        except self.client.exceptions.ClientError as e:
            if e.response.get("Error", {}).get("Code") in ("404", "NoSuchKey", "NotFound"):
                return False
            raise

    @contextmanager
    def open_write(self, key: str, content_type: str | None = None) -> Iterator[BinaryIO]:
        writer = S3MultipartWriter(
            self.client, self.bucket, key, content_type=content_type, part_size=self.part_size
        )
        try:
            yield writer  # type: ignore[misc]
        except BaseException:
            writer.abort()
            raise
        writer.close()

    def read_bytes(self, key: str) -> bytes:
        return self.client.get_object(Bucket=self.bucket, Key=key)["Body"].read()

    def list_keys(self, prefix: str) -> list[str]:
        keys: list[str] = []
        paginator = self.client.get_paginator("list_objects_v2")
        for page in paginator.paginate(Bucket=self.bucket, Prefix=prefix):
            keys.extend(obj["Key"] for obj in page.get("Contents", []))
        return sorted(keys)


def boto3_session(settings: Settings) -> Any:
    import boto3

    return boto3.Session(profile_name=settings.aws_profile or None, region_name=settings.aws_region)


def build_storage(settings: Settings) -> Storage:
    if settings.storage_backend == "s3":
        client = boto3_session(settings).client("s3")
        return S3Storage(settings.lake_bucket, client)
    return LocalStorage(settings.local_data_dir)
