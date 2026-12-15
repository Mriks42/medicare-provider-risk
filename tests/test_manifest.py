"""Manifest decisions and idempotency: a second run never downloads or loads the same file again."""

from __future__ import annotations

import json

import pytest

from mpr_pipeline.manifest import (
    Action,
    InMemoryManifestStore,
    ManifestEntry,
    Status,
    plan_action,
)


@pytest.mark.parametrize(
    ("status", "needs_load", "expected"),
    [
        (None, True, Action.DOWNLOAD),
        (Status.DOWNLOADED, True, Action.LOAD_ONLY),
        (Status.DOWNLOADED, False, Action.SKIP),
        (Status.LOADED, True, Action.SKIP),
        (Status.ARCHIVED, False, Action.SKIP),
    ],
)
def test_plan_action(status, needs_load, expected):
    existing = None if status is None else ManifestEntry("s", "i", "r", status=status)
    assert plan_action(existing, needs_load=needs_load) is expected


def run_ingest(store, items, downloads, *, fail_load_for=frozenset()):
    """Mimics the two assets: store files, then load what is pending."""
    for item, release in items:
        if plan_action(store.get("src", item, release)) is Action.DOWNLOAD:
            downloads.append(item)
            store.upsert(ManifestEntry("src", item, release, rows_source=10))
    for entry in store.pending_loads("src"):
        if entry.item in fail_load_for:
            continue
        entry.status = Status.LOADED
        entry.rows_loaded = entry.rows_source
        store.upsert(entry)


def test_second_run_is_a_no_op():
    store = InMemoryManifestStore()
    items = [("year=2021", "2025-03-26"), ("year=2022", "2025-03-26"), ("year=2023", "2025-09-09")]
    downloads: list[str] = []
    run_ingest(store, items, downloads)
    assert downloads == ["year=2021", "year=2022", "year=2023"]
    assert store.pending_loads("src") == []

    downloads.clear()
    run_ingest(store, items, downloads)
    assert downloads == []


def test_interrupted_load_resumes_without_redownloading():
    store = InMemoryManifestStore()
    items = [("year=2022", "2025-03-26"), ("year=2023", "2025-09-09")]
    downloads: list[str] = []
    run_ingest(store, items, downloads, fail_load_for={"year=2023"})
    assert [e.item for e in store.pending_loads("src")] == ["year=2023"]

    downloads.clear()
    run_ingest(store, items, downloads)
    assert downloads == []
    assert store.pending_loads("src") == []
    assert store.get("src", "year=2023", "2025-09-09").status == Status.LOADED


def test_new_release_of_same_year_is_downloaded():
    store = InMemoryManifestStore()
    downloads: list[str] = []
    run_ingest(store, [("year=2023", "2025-09-09")], downloads)
    run_ingest(store, [("year=2023", "2026-02-01")], downloads)  # CMS re-released the file
    assert downloads == ["year=2023", "year=2023"]
    assert store.get("src", "year=2023", "2025-09-09") is not None  # old release kept


def test_entry_serializes_to_json():
    entry = ManifestEntry("leie", "UPDATED", "2026-12-10", details={"label": "11-2026"})
    data = json.loads(entry.to_json())
    assert data["details"]["label"] == "11-2026"
    assert data["status"] == "downloaded"


def test_bind_params_are_plain_values():
    from mpr_pipeline.manifest import bind_params

    params = bind_params(ManifestEntry("leie", "UPDATED", "2026-12-10", status=Status.LOADED))
    assert params["status"] == "loaded" and type(params["status"]) is str
    assert params["details"] == "{}"
