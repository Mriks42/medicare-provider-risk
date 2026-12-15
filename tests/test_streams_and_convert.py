from __future__ import annotations

import hashlib
import io

import pyarrow.parquet as pq

from mpr_common.streams import (
    UTF8_BOM,
    ChunkReader,
    HashingIterator,
    read_first_line,
    strip_bom,
)
from mpr_pipeline.convert import csv_bytes_to_parquet_bytes, csv_to_parquet, parse_header


def chunks(data: bytes, size: int):
    return (data[i : i + size] for i in range(0, len(data), size))


def test_hashing_iterator_matches_sha256():
    data = b"x" * 10_000 + b"y" * 777
    it = HashingIterator(chunks(data, 1000))
    assert b"".join(it) == data
    assert it.hexdigest == hashlib.sha256(data).hexdigest()
    assert it.nbytes == len(data)


def test_header_peek_and_replay_reconstructs_stream():
    data = b'"A","B,with comma"\n1,2\n3,4\n'
    it = HashingIterator(chunks(data, 5))
    line, consumed = read_first_line(it)
    assert parse_header(line) == ["A", "B,with comma"]
    replayed = ChunkReader(it, prefix=consumed).read()
    assert replayed == data
    assert it.hexdigest == hashlib.sha256(data).hexdigest()


def test_bom_is_stripped_from_header():
    assert parse_header(UTF8_BOM + b"Rndrng_NPI,Tot_Benes") == ["Rndrng_NPI", "Tot_Benes"]
    assert strip_bom(UTF8_BOM + b"abc") == b"abc"


def test_leie_csv_to_parquet_keeps_text_exactly(fixtures):
    raw = (fixtures / "leie_sample.csv").read_bytes()
    parquet, result = csv_bytes_to_parquet_bytes(raw)
    assert result.rows == 3
    assert result.columns[0] == "LASTNAME" and "EXCLTYPE" in result.columns
    table = pq.read_table(io.BytesIO(parquet))
    assert all(str(f.type) == "string" for f in table.schema)
    rows = table.to_pylist()
    assert rows[0]["NPI"] == "0000000000"  # leading zeros kept
    assert rows[1]["ZIP"] == "02134"
    assert rows[1]["ADDRESS"] == "C/O\nSUITE 2"  # newline inside a quoted field
    assert rows[0]["LASTNAME"] is None  # empty string -> null
    assert rows[2]["EXCLDATE"] == "20260820"


def test_streaming_conversion_matches_in_memory(fixtures):
    raw = (fixtures / "leie_sample.csv").read_bytes()
    it = HashingIterator(chunks(raw, 64))
    line, consumed = read_first_line(it)
    out = io.BytesIO()
    result = csv_to_parquet(
        io.BufferedReader(ChunkReader(it, prefix=consumed)),
        out,
        parse_header(line),
        block_size=1 << 10,
    )
    assert result.rows == 3
    expected = pq.read_table(io.BytesIO(csv_bytes_to_parquet_bytes(raw)[0])).to_pylist()
    assert pq.read_table(io.BytesIO(out.getvalue())).to_pylist() == expected
