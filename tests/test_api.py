"""API routes against a real Postgres loaded from the dbt CI build (see conftest.app_db)."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

PASSWORD = "correct horse battery staple"


def _make_user(email: str, role: str = "investigator") -> None:
    from mpr_api.auth import hash_password
    from mpr_common.db import session_scope
    from mpr_common.models import User

    with session_scope() as s:
        s.add(
            User(
                email=email,
                name=email.split("@")[0],
                role=role,
                password_hash=hash_password(PASSWORD),
            )
        )


@pytest.fixture(scope="module")
def client(app_db: dict[str, Any]) -> Iterator[TestClient]:
    from mpr_api.main import create_app
    from mpr_api.routes import meta

    meta._CACHE.clear()
    with TestClient(create_app()) as c:
        yield c


def _login(client: TestClient, email: str) -> dict[str, str]:
    r = client.post("/api/auth/login", json={"email": email, "password": PASSWORD})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


@pytest.fixture(scope="module")
def auth(client: TestClient) -> dict[str, str]:
    email = f"inv-{uuid.uuid4().hex[:6]}@example.org"
    _make_user(email)
    return _login(client, email)


def test_healthz_needs_no_login(client: TestClient) -> None:
    assert client.get("/healthz").json() == {"status": "ok"}


@pytest.mark.parametrize(
    "path",
    [
        "/api/meta",
        "/api/providers",
        "/api/providers/1000000015",
        "/api/model",
        "/api/health",
        "/api/jobs",
    ],
)
def test_data_routes_need_a_token(client: TestClient, path: str) -> None:
    assert client.get(path).status_code == 401
    assert client.get(path, headers={"Authorization": "Bearer not-a-jwt"}).status_code == 401


def test_login_rejects_a_wrong_password_and_unknown_email(
    client: TestClient, auth: dict[str, str]
) -> None:
    assert (
        client.post(
            "/api/auth/login", json={"email": "nobody@example.org", "password": PASSWORD}
        ).status_code
        == 401
    )
    me = client.get("/api/auth/me", headers=auth).json()
    r = client.post("/api/auth/login", json={"email": me["email"], "password": "wrong password!"})
    assert r.status_code == 401


def test_expired_token_is_rejected(client: TestClient, auth: dict[str, str]) -> None:
    from datetime import UTC, datetime, timedelta

    from mpr_api.auth import create_token
    from mpr_common.db import session_scope
    from mpr_common.models import User

    with session_scope() as s:
        user = s.query(User).first()
        assert user is not None
        token, _ = create_token(user, now=datetime.now(UTC) - timedelta(days=1))
    assert client.get("/api/meta", headers={"Authorization": f"Bearer {token}"}).status_code == 401


def test_meta_has_the_disclaimer_filters_and_no_ai_features(
    client: TestClient, auth: dict[str, str]
) -> None:
    m = client.get("/api/meta", headers=auth).json()
    assert m["disclaimer"] == "Prioritization for investigators, not a fraud verdict."
    assert m["data_year"] == 2023 and m["n_scored"] == 8 and m["tier_high"] == 1
    assert "IL" in m["states"] and any(
        s["specialty"] == "Internal Medicine" for s in m["specialties"]
    )
    assert m["ai_features"] == []


def test_risk_list_is_ordered_by_rank_and_paginated(
    client: TestClient, auth: dict[str, str]
) -> None:
    r = client.get("/api/providers", params={"page_size": 3}, headers=auth).json()
    assert r["total"] == 8 and [i["rank"] for i in r["items"]] == [1, 2, 3]
    assert r["items"][0]["npi"] == "1000000015" and r["items"][0]["tier"] == "high"
    assert r["items"][0]["npi_label"] == "NPI 1000000015"
    page3 = client.get("/api/providers", params={"page_size": 3, "page": 3}, headers=auth).json()
    assert [i["rank"] for i in page3["items"]] == [7, 8]


def test_risk_list_filters_sort_and_search(client: TestClient, auth: dict[str, str]) -> None:
    high = client.get("/api/providers", params={"tier": "high"}, headers=auth).json()
    assert high["total"] == 1
    allergy = client.get(
        "/api/providers", params={"specialty": "Allergy/Immunology"}, headers=auth
    ).json()
    assert [i["npi"] for i in allergy["items"]] == ["1000000003"]
    by_npi = client.get("/api/providers", params={"q": "100000001"}, headers=auth).json()
    assert {i["npi"] for i in by_npi["items"]} == {"1000000010", "1000000011", "1000000015"}
    excluded = client.get("/api/providers", params={"excluded": "true"}, headers=auth).json()
    assert excluded["total"] == 3 and all(i["currently_excluded"] for i in excluded["items"])
    by_pay = client.get(
        "/api/providers", params={"sort": "payment", "order": "desc"}, headers=auth
    ).json()
    pays = [i["total_payment_amount"] for i in by_pay["items"]]
    assert pays == sorted(pays, reverse=True)


def test_risk_list_sort_keeps_the_rank_index_usable(
    client: TestClient, auth: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """`order by rank asc nulls first` didn't match the (rank) and (state, rank) indexes, so every
    list request sorted all 1.3M rows: 8-25 s on the small RDS instance (M8). rank and percentile
    are never null and keep Postgres's default null order; other columns put missing values last."""
    import mpr_api.routes.providers as providers

    seen: list[str] = []
    real = providers.fetch_all

    def spy(query: str, *args: Any, **kwargs: Any) -> Any:
        seen.append(query)
        return real(query, *args, **kwargs)

    monkeypatch.setattr(providers, "fetch_all", spy)
    for params in ({"state": "IL"}, {"order": "desc"}, {"sort": "payment", "order": "desc"}):
        assert client.get("/api/providers", params=params, headers=auth).status_code == 200
    assert "order by rank asc, rank asc, npi asc" in seen[0]
    assert "order by rank desc, rank asc, npi asc" in seen[1]
    assert "order by total_payment_amount desc nulls last, rank asc" in seen[2]
    assert not any("nulls first" in q for q in seen)


def test_risk_list_refuses_unknown_sorts_and_huge_pages(
    client: TestClient, auth: dict[str, str]
) -> None:
    assert (
        client.get(
            "/api/providers", params={"sort": "rank; drop table x"}, headers=auth
        ).status_code
        == 422
    )
    assert client.get("/api/providers", params={"page_size": 5000}, headers=auth).status_code == 422
    assert client.get("/api/providers", params={"tier": "extreme"}, headers=auth).status_code == 422


def test_profile_has_reasons_history_years_and_peers(
    client: TestClient, auth: dict[str, str]
) -> None:
    p = client.get("/api/providers/1000000015", headers=auth).json()
    assert (
        p["risk"]["tier"] == "high"
        and p["risk"]["reasons"][0]["feature"] == "services_per_bene_z_spec_state"
    )
    assert [y["data_year"] for y in p["years"]] == [2021, 2022, 2023]
    assert {(h["model_version"], h["data_year"]) for h in p["history"]} >= {
        ("2", 2022),
        ("2", 2023),
    }
    assert set(p["peers"]) == {"IL", "ALL"}
    assert p["disclaimer"].startswith("Prioritization")


def test_profile_errors(client: TestClient, auth: dict[str, str]) -> None:
    assert client.get("/api/providers/123", headers=auth).status_code == 422
    assert client.get("/api/providers/9999999999", headers=auth).status_code == 404


def test_peer_distribution(client: TestClient, auth: dict[str, str]) -> None:
    groups = client.get(
        "/api/peers/groups", params={"specialty": "Internal Medicine"}, headers=auth
    ).json()
    assert {g["state"] for g in groups} == {"IL", "ALL"}
    d = client.get(
        "/api/peers/distribution",
        params={"specialty": "Internal Medicine", "state": "IL", "measure": "services_per_bene"},
        headers=auth,
    ).json()
    assert d["providers"] == 7 and sum(b["providers"] for b in d["histogram"]) == 7
    assert d["outliers"][0]["npi"] == "1000000015"  # the high biller of the fixture peer group
    assert (
        client.get(
            "/api/peers/distribution", params={"specialty": "Nope"}, headers=auth
        ).status_code
        == 404
    )
    bad = client.get(
        "/api/peers/distribution",
        params={"specialty": "Internal Medicine", "measure": "x; --"},
        headers=auth,
    )
    assert bad.status_code == 422


def test_model_and_health_pages(client: TestClient, auth: dict[str, str]) -> None:
    m = client.get("/api/model", headers=auth).json()
    assert m["model"]["model_version"] == "2" and m["model"]["report"]["results"]
    assert len(m["limitations"]) >= 5
    h = client.get("/api/health", headers=auth).json()
    assert {s["source"] for s in h["sources"]} == {"leie", "cms_by_provider"}
    assert h["runs"][0]["run_key"] == "dagster-run-new"
    assert h["live_check"] and h["drift"][0]["feature"] in ("pay_per_bene", "model_score")
    assert h["export"]["export_id"] == "test-export"


def test_demo_mode_hides_names_npi_labels_and_cities(
    client: TestClient, auth: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    from mpr_common.settings import get_settings

    real = client.get("/api/providers", params={"page_size": 1}, headers=auth).json()["items"][0]
    monkeypatch.setenv("MASK_PROVIDER_NAMES", "true")
    get_settings.cache_clear()
    try:
        masked = client.get("/api/providers", params={"page_size": 1}, headers=auth).json()[
            "items"
        ][0]
        profile = client.get(f"/api/providers/{real['npi']}", headers=auth).json()
    finally:
        monkeypatch.setenv("MASK_PROVIDER_NAMES", "false")
        get_settings.cache_clear()
    assert (
        masked["display_name"].startswith("Provider ")
        and masked["display_name"] != real["display_name"]
    )
    assert masked["npi_label"] == "NPI hidden" and masked["city"] is None
    assert profile["risk"]["display_name"] == masked["display_name"]  # stable pseudonym


def test_export_job_end_to_end_and_ownership(client: TestClient, auth: dict[str, str]) -> None:
    from sqlalchemy.orm import sessionmaker

    from mpr_common.db import get_engine
    from mpr_common.settings import get_settings
    from mpr_common.storage import build_storage
    from mpr_worker.handlers import HANDLERS, Context
    from mpr_worker.main import run_once

    r = client.post("/api/jobs/exports", json={"state": "IL", "limit": 3}, headers=auth)
    assert r.status_code == 202 and r.json()["status"] == "queued"
    job_id = r.json()["id"]
    assert client.get(f"/api/jobs/{job_id}/download", headers=auth).status_code == 409

    settings = get_settings()
    ctx = Context(engine=get_engine(), storage=build_storage(settings), settings=settings)
    assert run_once(
        sessionmaker(bind=get_engine(), expire_on_commit=False), ctx, HANDLERS, "test-worker"
    )
    job = client.get(f"/api/jobs/{job_id}", headers=auth).json()
    assert job["status"] == "succeeded" and job["result"]["rows"] == 3 and job["attempts"] == 1
    assert job["duration_ms"] is not None and job["cost_usd"] == 0

    csv_text = client.get(f"/api/jobs/{job_id}/download", headers=auth).text
    lines = csv_text.splitlines()
    assert lines[0] == "# Prioritization for investigators, not a fraud verdict."
    assert lines[1].startswith("rank,tier,percentile,npi") and len(lines) == 2 + 3

    other = f"other-{uuid.uuid4().hex[:6]}@example.org"
    _make_user(other)
    assert client.get(f"/api/jobs/{job_id}", headers=_login(client, other)).status_code == 404
