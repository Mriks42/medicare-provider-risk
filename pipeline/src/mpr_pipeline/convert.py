"""CSV -> Parquet conversion that streams and keeps every column as text (raw fidelity: ZIPs, NPIs, codes)."""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass
from typing import BinaryIO

import pyarrow as pa
import pyarrow.csv as pacsv
import pyarrow.parquet as pq

from mpr_common.streams import strip_bom


@dataclass(frozen=True)
class ConversionResult:
    rows: int
    columns: list[str]


def parse_header(line: bytes, encoding: str = "utf-8") -> list[str]:
    text = strip_bom(line).decode(encoding)
    return [c.strip() for c in next(csv.reader([text]))]


def csv_to_parquet(
    source: BinaryIO,
    sink: BinaryIO,
    columns: list[str],
    *,
    encoding: str = "utf8",
    block_size: int = 16 << 20,
) -> ConversionResult:
    """Stream CSV from `source` into a zstd Parquet file on `sink`.

    Every column is read as a string, so no leading zeros or codes are lost. Empty fields become null.
    `columns` is the header (see parse_header), used to force string types before reading starts.
    """
    if len(set(columns)) != len(columns):
        raise ValueError("duplicate column names in CSV header")
    reader = pacsv.open_csv(
        source,
        read_options=pacsv.ReadOptions(block_size=block_size, encoding=encoding),
        parse_options=pacsv.ParseOptions(newlines_in_values=True),
        convert_options=pacsv.ConvertOptions(
            column_types={c: pa.string() for c in columns},
            strings_can_be_null=True,
            quoted_strings_can_be_null=True,
            null_values=[""],
        ),
    )
    rows = 0
    with pq.ParquetWriter(sink, reader.schema, compression="zstd") as writer:
        for batch in reader:
            writer.write_batch(batch)
            rows += batch.num_rows
    return ConversionResult(rows=rows, columns=list(reader.schema.names))


def csv_bytes_to_parquet_bytes(
    data: bytes, *, encoding: str = "utf8"
) -> tuple[bytes, ConversionResult]:
    """Convenience for small files (LEIE) that are read fully into memory."""
    first_line = data.split(b"\n", 1)[0].rstrip(b"\r")
    columns = parse_header(first_line, "latin-1" if encoding == "latin-1" else "utf-8")
    out = io.BytesIO()
    result = csv_to_parquet(io.BytesIO(strip_bom(data)), out, columns, encoding=encoding)
    return out.getvalue(), result
