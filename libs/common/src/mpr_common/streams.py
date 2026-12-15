"""Small stream helpers so large downloads flow straight through to storage without touching disk."""

from __future__ import annotations

import hashlib
import io
from collections.abc import Iterable, Iterator

UTF8_BOM = b"\xef\xbb\xbf"


class HashingIterator:
    """Wraps an iterator of byte chunks and keeps a SHA-256 and a byte count of everything it yields."""

    def __init__(self, chunks: Iterable[bytes]) -> None:
        self._it = iter(chunks)
        self._sha = hashlib.sha256()
        self.nbytes = 0

    def __iter__(self) -> HashingIterator:
        return self

    def __next__(self) -> bytes:
        chunk = next(self._it)
        self._sha.update(chunk)
        self.nbytes += len(chunk)
        return chunk

    @property
    def hexdigest(self) -> str:
        return self._sha.hexdigest()


class ChunkReader(io.RawIOBase):
    """Read-only file object over an iterator of byte chunks, with optional bytes replayed first."""

    def __init__(self, chunks: Iterator[bytes], prefix: bytes = b"") -> None:
        super().__init__()
        self._it = chunks
        self._buf = bytearray(prefix)

    def readable(self) -> bool:
        return True

    def readinto(self, b: bytearray | memoryview) -> int:  # type: ignore[override]
        while not self._buf:
            try:
                self._buf.extend(next(self._it))
            except StopIteration:
                return 0
        n = min(len(b), len(self._buf))
        b[:n] = self._buf[:n]
        del self._buf[:n]
        return n


def read_first_line(chunks: Iterator[bytes], limit: int = 1 << 20) -> tuple[bytes, bytes]:
    """Consume chunks until the first newline.

    Returns (first_line_without_newline, all_consumed_bytes). The consumed bytes must be
    replayed in front of the rest of the stream (see ChunkReader's prefix).
    """
    consumed = bytearray()
    while b"\n" not in consumed:
        try:
            consumed.extend(next(chunks))
        except StopIteration:
            break
        if len(consumed) > limit:
            raise ValueError("no newline found in the first chunk of the file")
    line = bytes(consumed).split(b"\n", 1)[0].rstrip(b"\r")
    return line, bytes(consumed)


def strip_bom(data: bytes) -> bytes:
    return data[len(UTF8_BOM) :] if data.startswith(UTF8_BOM) else data
