"""Ingest the OIG LEIE: the monthly full database, its record layout, and the monthly supplements.

LEIE only lists current exclusions (reinstated people are removed), so every monthly download is
kept permanently, along with every supplement file still online. That is how history builds up.
"""

import hashlib
import time
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

import dagster as dg
import httpx
from dagster_snowflake import SnowflakeResource

from mpr_common import http
from mpr_common.settings import get_settings
from mpr_common.storage import Storage
from mpr_pipeline.assets.loading import load_pending, markdown_table
from mpr_pipeline.convert import csv_bytes_to_parquet_bytes
from mpr_pipeline.manifest import (
    Action,
    ManifestEntry,
    ManifestStore,
    SnowflakeManifestStore,
    Status,
    now_utc,
    plan_action,
)
from mpr_pipeline.resources import StorageResource
from mpr_pipeline.sources.leie import fetch_leie_page

LEIE_SOURCE = "leie"
SUPPLEMENT_SOURCE = "leie_supplements"
LAYOUT_SOURCE = "leie_record_layout"
LEIE_TABLE = "MPR.RAW.LEIE_SNAPSHOTS"
SUPPLEMENT_TABLE = "MPR.RAW.LEIE_SUPPLEMENTS"
REQUIRED_COLUMNS = {"LASTNAME", "BUSNAME", "NPI", "EXCLTYPE", "EXCLDATE"}
POLITE_DELAY_SECONDS = 0.5


def _store_csv(
    store: Storage,
    manifest: ManifestStore,
    *,
    source: str,
    item: str,
    release: str,
    url: str,
    data: bytes,
    folder: str,
    stem: str,
    run_id: str,
    details: dict[str, Any],
    last_modified: str | None,
) -> ManifestEntry:
    parquet, result = csv_bytes_to_parquet_bytes(data)
    missing = REQUIRED_COLUMNS - {c.upper() for c in result.columns}
    if missing:
        raise dg.Failure(
            f"{url} doesn't look like an LEIE file (missing columns {sorted(missing)})"
        )
    csv_key = f"{folder}/{stem}.csv"
    parquet_key = f"{folder}/{stem}.parquet"
    store.write_bytes(csv_key, data, "text/csv")
    store.write_bytes(parquet_key, parquet, "application/vnd.apache.parquet")
    entry = ManifestEntry(
        source=source,
        item=item,
        release=release,
        source_url=url,
        release_date=release if len(release) == 10 else None,
        http_last_modified=last_modified,
        storage_uri=store.uri(parquet_key),
        stage_path=parquet_key,
        sha256=hashlib.sha256(data).hexdigest(),
        bytes=len(data),
        rows_source=result.rows,
        status=Status.DOWNLOADED,
        downloaded_at=now_utc(),
        run_id=run_id,
        details={
            "storage_key": parquet_key,
            "original_csv_key": csv_key,
            "columns": result.columns,
            "parquet_bytes": len(parquet),
            **details,
        },
    )
    store.write_bytes(
        f"{folder}/{stem}._manifest.json", entry.to_json().encode(), "application/json"
    )
    manifest.upsert(entry)
    return entry


def _release_date(client: httpx.Client, url: str) -> str:
    return http.last_modified(client, url) or datetime.now(UTC).date().isoformat()


@dg.asset(
    group_name="ingest",
    kinds={"python", "s3"},
    description=(
        "OIG LEIE monthly database (UPDATED.csv), its record layout PDF, and every monthly "
        "supplement still online, archived permanently in the raw zone (CSV original + Parquet)."
    ),
)
def leie_files(
    context: dg.AssetExecutionContext, storage: StorageResource, snowflake: SnowflakeResource
) -> dg.MaterializeResult:
    settings = get_settings()
    store = storage.get()
    manifest = SnowflakeManifestStore(snowflake.get_connection)
    summary: list[dict[str, Any]] = []
    with http.make_client(settings) as client:
        page = fetch_leie_page(client)

        # 1. Full database
        release = _release_date(client, page.updated_url)
        existing = manifest.get(LEIE_SOURCE, "UPDATED", release)
        if plan_action(existing) is Action.DOWNLOAD:
            started = time.monotonic()
            data = http.get(client, page.updated_url).content
            entry = _store_csv(
                store,
                manifest,
                source=LEIE_SOURCE,
                item="UPDATED",
                release=release,
                url=page.updated_url,
                data=data,
                folder=f"raw/{LEIE_SOURCE}/release={release}",
                stem="UPDATED",
                run_id=context.run_id,
                details={"label": page.updated_label, "covers_through": page.covers_through},
                last_modified=release,
            )
            summary.append(
                {
                    "file": "UPDATED.csv",
                    "release": release,
                    "label": page.updated_label,
                    "rows": entry.rows_source,
                    "seconds": round(time.monotonic() - started, 1),
                }
            )
        else:
            summary.append({"file": "UPDATED.csv", "release": release, "action": "already stored"})

        # 2. Record layout (a document: archived, not loaded)
        if page.layout_url:
            layout_release = _release_date(client, page.layout_url)
            if (
                plan_action(manifest.get(LAYOUT_SOURCE, "layout", layout_release))
                is Action.DOWNLOAD
            ):
                pdf = http.get(client, page.layout_url).content
                key = f"raw/{LAYOUT_SOURCE}/release={layout_release}/leie_record_layout.pdf"
                store.write_bytes(key, pdf, "application/pdf")
                manifest.upsert(
                    ManifestEntry(
                        source=LAYOUT_SOURCE,
                        item="layout",
                        release=layout_release,
                        source_url=page.layout_url,
                        release_date=layout_release,
                        storage_uri=store.uri(key),
                        stage_path=key,
                        sha256=hashlib.sha256(pdf).hexdigest(),
                        bytes=len(pdf),
                        status=Status.ARCHIVED,
                        downloaded_at=now_utc(),
                        run_id=context.run_id,
                        details={"storage_key": key},
                    )
                )
                summary.append({"file": "leie_record_layout.pdf", "release": layout_release})

        # 3. Monthly supplements still online (OIG keeps only about 12 months)
        new_supplements = 0
        for sup in page.supplements:
            time.sleep(POLITE_DELAY_SECONDS)
            sup_release = _release_date(client, sup.url)
            item = f"month={sup.month}/{sup.kind}"
            if (
                plan_action(manifest.get(SUPPLEMENT_SOURCE, item, sup_release))
                is not Action.DOWNLOAD
            ):
                continue
            data = http.get(client, sup.url).content
            entry = _store_csv(
                store,
                manifest,
                source=SUPPLEMENT_SOURCE,
                item=item,
                release=sup_release,
                url=sup.url,
                data=data,
                folder=f"raw/{SUPPLEMENT_SOURCE}/month={sup.month}/release={sup_release}",
                stem=sup.kind,
                run_id=context.run_id,
                details={"month": sup.month, "kind": sup.kind},
                last_modified=sup_release,
            )
            new_supplements += 1
            summary.append(
                {
                    "file": f"{sup.month} {sup.kind}",
                    "release": sup_release,
                    "rows": entry.rows_source,
                }
            )
        context.log.info(
            f"LEIE: {len(page.supplements)} supplement files online, {new_supplements} new"
        )
    return dg.MaterializeResult(
        metadata={
            "label": page.updated_label or "",
            "covers_through": page.covers_through or "",
            "supplements_online": len(page.supplements),
            "files": dg.MetadataValue.md(markdown_table(summary)),
        }
    )


@dg.multi_asset(
    specs=[
        dg.AssetSpec(
            "leie_snapshots_raw_table",
            group_name="ingest",
            kinds={"snowflake"},
            deps=[leie_files],
            description=(
                "COPY INTO MPR.RAW.LEIE_SNAPSHOTS: one copy of the full list per monthly "
                "release, row counts verified."
            ),
        ),
        dg.AssetSpec(
            "leie_supplements_raw_table",
            group_name="ingest",
            kinds={"snowflake"},
            deps=[leie_files],
            description=(
                "COPY INTO MPR.RAW.LEIE_SUPPLEMENTS: monthly new exclusions and reinstatements, "
                "row counts verified."
            ),
        ),
    ],
)
def leie_raw_tables(
    context: dg.AssetExecutionContext, storage: StorageResource, snowflake: SnowflakeResource
) -> Iterator[dg.MaterializeResult]:
    manifest = SnowflakeManifestStore(snowflake.get_connection)
    store = storage.get()
    snapshots = load_pending(
        context,
        snowflake,
        manifest,
        store,
        source=LEIE_SOURCE,
        table=LEIE_TABLE,
        extra_columns={"_RELEASE": "VARCHAR", "_LABEL": "VARCHAR", "_COVERS_THROUGH": "DATE"},
        constants_for=lambda e: {
            "_RELEASE": e.release,
            "_LABEL": e.details.get("label"),
            "_COVERS_THROUGH": e.details.get("covers_through"),
        },
    )
    supplements = load_pending(
        context,
        snowflake,
        manifest,
        store,
        source=SUPPLEMENT_SOURCE,
        table=SUPPLEMENT_TABLE,
        extra_columns={"_MONTH": "VARCHAR", "_KIND": "VARCHAR", "_RELEASE": "VARCHAR"},
        constants_for=lambda e: {
            "_MONTH": e.details["month"],
            "_KIND": e.details["kind"],
            "_RELEASE": e.release,
        },
    )
    yield dg.MaterializeResult(
        asset_key="leie_snapshots_raw_table",
        metadata={"snapshots": dg.MetadataValue.md(markdown_table(snapshots))},
    )
    yield dg.MaterializeResult(
        asset_key="leie_supplements_raw_table",
        metadata={
            "supplements_loaded": len(supplements),
            "supplement_rows": sum(r["rows"] for r in supplements),
        },
    )
