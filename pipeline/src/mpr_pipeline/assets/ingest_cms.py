"""Ingest CMS 'Medicare Physician & Other Practitioners - by Provider' (one row per provider per year)."""

import io
import time
from typing import Any

import dagster as dg
import httpx
import pyarrow as pa
from dagster_snowflake import SnowflakeResource
from pydantic import Field

from mpr_common import http
from mpr_common.settings import get_settings
from mpr_common.storage import Storage
from mpr_common.streams import ChunkReader, HashingIterator, read_first_line, strip_bom
from mpr_pipeline.assets.loading import load_pending, markdown_table
from mpr_pipeline.convert import ConversionResult, csv_to_parquet, parse_header
from mpr_pipeline.manifest import (
    Action,
    ManifestEntry,
    SnowflakeManifestStore,
    Status,
    now_utc,
    plan_action,
)
from mpr_pipeline.resources import StorageResource
from mpr_pipeline.sources.cms import CmsRelease, expected_rows, fetch_catalog, parse_catalog

CMS_SOURCE = "cms_by_provider"
CMS_TABLE = "MPR.RAW.CMS_BY_PROVIDER"
PARQUET_CT = "application/vnd.apache.parquet"


class CmsIngestConfig(dg.Config):
    years: list[int] = Field(
        default_factory=list,
        description="Data years to ingest. Empty means DEV_YEARS from settings.",
    )
    all_years: bool = Field(default=False, description="Ingest every year in the CMS catalog.")


@http.with_retries
def _stream_convert(
    client: httpx.Client, url: str, store: Storage, key: str, encoding: str
) -> tuple[ConversionResult, str, int, int, str | None]:
    """Stream one CSV from CMS straight into a Parquet object in storage. Nothing touches local disk."""
    with client.stream("GET", url) as resp:
        http.check_status(resp)
        last_mod = resp.headers.get("last-modified")
        hashing = HashingIterator(resp.iter_bytes(chunk_size=1 << 20))
        header, consumed = read_first_line(hashing)
        columns = parse_header(header, "utf-8" if encoding == "utf8" else encoding)
        source = io.BufferedReader(ChunkReader(hashing, prefix=strip_bom(consumed)), 1 << 20)
        with store.open_write(key, PARQUET_CT) as sink:
            result = csv_to_parquet(source, sink, columns, encoding=encoding)
            parquet_bytes = sink.tell()
    return result, hashing.hexdigest, hashing.nbytes, parquet_bytes, last_mod


def _download(
    context: dg.AssetExecutionContext,
    client: httpx.Client,
    store: Storage,
    rel: CmsRelease,
    key: str,
) -> tuple[ConversionResult, str, int, int, str | None, str]:
    for encoding in ("utf8", "latin-1"):
        try:
            return (*_stream_convert(client, rel.csv_url, store, key, encoding), encoding)
        except pa.ArrowInvalid as e:
            if encoding == "utf8" and "utf8" in str(e).lower():
                context.log.warning(f"{rel.year}: not valid UTF-8, retrying as latin-1 ({e})")
                continue
            raise
    raise AssertionError("unreachable")


@dg.asset(
    group_name="ingest",
    kinds={"python", "s3"},
    description=(
        "CMS by-provider CSVs from data.cms.gov, streamed into the lake raw zone as Parquet "
        "(raw/cms_by_provider/year=<year>/release=<catalog modified date>/). Idempotent."
    ),
)
def cms_by_provider_files(
    context: dg.AssetExecutionContext,
    config: CmsIngestConfig,
    storage: StorageResource,
    snowflake: SnowflakeResource,
) -> dg.MaterializeResult:
    settings = get_settings()
    store = storage.get()
    manifest = SnowflakeManifestStore(snowflake.get_connection)
    summary: list[dict[str, Any]] = []
    with http.make_client(settings) as client:
        releases = parse_catalog(fetch_catalog(client))
        available = {r.year for r in releases}
        wanted = available if config.all_years else set(config.years or settings.dev_year_list)
        missing = sorted(wanted - available)
        if missing:
            raise dg.Failure(f"years not in the CMS catalog yet: {missing}")
        for rel in (r for r in releases if r.year in wanted):
            item = f"year={rel.year}"
            existing = manifest.get(CMS_SOURCE, item, rel.modified)
            action = plan_action(existing)
            if action is not Action.DOWNLOAD:
                context.log.info(f"{item} release {rel.modified}: already stored ({action})")
                summary.append({"year": rel.year, "release": rel.modified, "action": action.value})
                continue
            key = f"raw/{CMS_SOURCE}/year={rel.year}/release={rel.modified}/data.parquet"
            expected = expected_rows(client, rel.api_dataset_id)
            started = time.monotonic()
            result, sha, nbytes, parquet_bytes, last_mod, encoding = _download(
                context, client, store, rel, key
            )
            seconds = round(time.monotonic() - started, 1)
            if expected is not None and result.rows != expected:
                raise dg.Failure(
                    f"{rel.year}: wrote {result.rows:,} rows but CMS reports {expected:,}"
                )
            entry = ManifestEntry(
                source=CMS_SOURCE,
                item=item,
                release=rel.modified,
                source_url=rel.csv_url,
                release_date=rel.modified,
                http_last_modified=last_mod,
                storage_uri=store.uri(key),
                stage_path=key,
                sha256=sha,
                bytes=nbytes,
                rows_source=result.rows,
                rows_expected=expected,
                target_table=CMS_TABLE,
                status=Status.DOWNLOADED,
                downloaded_at=now_utc(),
                run_id=context.run_id,
                details={
                    "storage_key": key,
                    "columns": result.columns,
                    "encoding": encoding,
                    "data_year": rel.year,
                    "catalog_title_date": rel.label,
                    "dictionary_url": rel.dictionary_url,
                    "landing_page": rel.landing_page,
                    "parquet_bytes": parquet_bytes,
                    "download_seconds": seconds,
                },
            )
            store.write_bytes(
                key.rsplit("/", 1)[0] + "/_manifest.json",
                entry.to_json().encode(),
                "application/json",
            )
            manifest.upsert(entry)
            context.log.info(
                f"{item}: {result.rows:,} rows, {nbytes / 1e6:.0f} MB CSV -> "
                f"{parquet_bytes / 1e6:.0f} MB Parquet in {seconds}s -> {store.uri(key)}"
            )
            summary.append(
                {
                    "year": rel.year,
                    "release": rel.modified,
                    "action": "downloaded",
                    "rows": result.rows,
                    "csv_mb": round(nbytes / 1e6),
                    "parquet_mb": round(parquet_bytes / 1e6),
                    "seconds": seconds,
                }
            )
    return dg.MaterializeResult(
        metadata={"years": sorted(wanted), "files": dg.MetadataValue.md(markdown_table(summary))}
    )


@dg.asset(
    group_name="ingest",
    kinds={"snowflake"},
    deps=[cms_by_provider_files],
    description="COPY INTO MPR.RAW.CMS_BY_PROVIDER from the raw zone, with row counts verified.",
)
def cms_by_provider_raw_table(
    context: dg.AssetExecutionContext, storage: StorageResource, snowflake: SnowflakeResource
) -> dg.MaterializeResult:
    manifest = SnowflakeManifestStore(snowflake.get_connection)
    store = storage.get()
    results = load_pending(
        context,
        snowflake,
        manifest,
        store,
        source=CMS_SOURCE,
        table=CMS_TABLE,
        extra_columns={"DATA_YEAR": "NUMBER(4,0)", "_RELEASE": "VARCHAR"},
        constants_for=lambda e: {"DATA_YEAR": int(e.details["data_year"]), "_RELEASE": e.release},
    )
    return dg.MaterializeResult(metadata={"loads": dg.MetadataValue.md(markdown_table(results))})
