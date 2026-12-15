"""LEIE -> NPI matching: name rules, specialty families, confidence levels and the cached client.

All registry responses are fake (built here or read from tests/fixtures); no network calls.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import pytest
from tenacity import wait_none

from mpr_common import http
from mpr_pipeline.matching import registry as reg
from mpr_pipeline.matching.registry import (
    BudgetExhausted,
    DictCache,
    NpiRegistryClient,
    RegistryQuery,
    match_record,
)
from mpr_pipeline.matching.scoring import (
    HIGH,
    LOW,
    MEDIUM,
    NAME_ONLY,
    NAME_STATE,
    NONE,
    NOT_SEARCHABLE,
    Candidate,
    LeieRecord,
    compact,
    decide,
    first_name_level,
    last_name_level,
)
from mpr_pipeline.matching.specialty import (
    compare_families,
    leie_families,
    leie_label_family,
    taxonomy_family,
)


def person(
    npi: str,
    first: str,
    last: str,
    *,
    middle: str = "",
    state: str = "IL",
    city: str = "SPRINGFIELD",
    taxonomy: str = "207R00000X",
    desc: str = "Internal Medicine",
    other_names: list[dict[str, str]] | None = None,
) -> dict[str, Any]:
    """A fake NPI-1 result in the registry's response shape."""
    return {
        "number": npi,
        "enumeration_type": "NPI-1",
        "basic": {"first_name": first, "last_name": last, "middle_name": middle, "status": "A"},
        "other_names": other_names or [],
        "addresses": [
            {"address_purpose": "LOCATION", "city": city, "state": state},
            {"address_purpose": "MAILING", "city": city, "state": state},
        ],
        "practiceLocations": [],
        "taxonomies": [{"code": taxonomy, "desc": desc, "primary": True, "state": state}],
    }


def leie(**kw: str) -> LeieRecord:
    base = {
        "exclusion_id": "x1",
        "last_name": "SAMPLE",
        "first_name": "ALEX",
        "middle_name": None,
        "state": "IL",
        "city": "SPRINGFIELD",
        "general_category": "PHYSICIAN (MD, DO)",
        "specialty": "INTERNAL MEDICINE",
    }
    base.update(kw)
    return LeieRecord(**base)  # type: ignore[arg-type]


def cands(*results: dict[str, Any]) -> list[Candidate]:
    return [Candidate.from_api(r) for r in results]


# --- names -----------------------------------------------------------------------------------


def test_compact_strips_punctuation_accents_and_suffixes() -> None:
    assert compact("O'Brien-Smith Jr.") == "OBRIENSMITH"
    assert compact("Peña") == "PENA"
    assert compact("  ") == ""


@pytest.mark.parametrize(
    ("a", "b", "level"),
    [
        ("TRUJILLO-SANDOVAL", "TRUJILLO SANDOVAL", "exact"),
        ("CRESPO ZAMORA", "CRESPO", "partial"),
        ("SMITH", "SMYTHE", "none"),
        ("DE LA CRUZ", "DELACRUZ", "exact"),
    ],
)
def test_last_name_level(a: str, b: str, level: str) -> None:
    assert last_name_level(a, b) == level


@pytest.mark.parametrize(
    ("a", "b", "level"),
    [
        ("MARY ANN", "MARY", "partial"),
        ("J", "JOHN", "partial"),
        ("JOHN", "JOHN", "exact"),
        ("JOHN", "JANE", "none"),
    ],
)
def test_first_name_level(a: str, b: str, level: str) -> None:
    assert first_name_level(a, b) == level


# --- specialty families ----------------------------------------------------------------------


def test_taxonomy_family_uses_longest_prefix() -> None:
    assert taxonomy_family("207R00000X") == "physician"
    assert taxonomy_family("363LF0000X") == "nurse_practitioner"
    assert taxonomy_family("3747P1801X") == "pharmacist"  # pharmacy technician, not aide
    assert taxonomy_family("3747A0650X") == "aide"
    assert taxonomy_family("999999999X") is None


@pytest.mark.parametrize(
    ("label", "family"),
    [
        ("PHYSICIAN (MD, DO)", "physician"),
        ("PHYSICIAN ASSISTANT", "physician_assistant"),
        ("NURSE/NURSES AIDE", "aide"),
        ("NURSING PROFESSION", "nurse"),
        ("PHYSICAL THERAPY", "therapist"),
        ("EMERGENCY MEDICINE", "physician"),
        ("EMERGENCY MED TECH", "ems"),
        ("BUS OWNER/EXEC", None),
        ("NO KNOWN AFFILIATION", None),
    ],
)
def test_leie_label_family(label: str, family: str | None) -> None:
    assert leie_label_family(label) == family


def test_compare_families() -> None:
    physician = leie_families("PHYSICIAN (MD, DO)", "INTERNAL MEDICINE")
    assert compare_families(physician, frozenset({"physician"})) == "match"
    assert compare_families(physician, frozenset({"nurse"})) == "conflict"
    assert compare_families(frozenset(), frozenset({"nurse"})) == "unknown"
    assert compare_families(frozenset({"nurse"}), frozenset({"nurse_practitioner"})) == "match"


# --- candidate parsing -----------------------------------------------------------------------


def test_candidate_from_api_reads_other_names_locations_and_license_states(
    fixtures: Path,
) -> None:
    payload = json.loads((fixtures / "npi_registry_response.json").read_text())
    c = Candidate.from_api(payload["results"][0])
    assert c.npi == "1999999999"
    assert [n.last for n in c.names] == ["O'SAMPLE-DOE", "SAMPLE"]
    assert c.states == {"MO", "IL", "KS"}  # addresses, practice location, license
    assert ("SAINTLOUIS", "MO") in c.cities
    assert c.primary_taxonomy == "Internal Medicine"


def test_former_name_counts_as_an_exact_name_match(fixtures: Path) -> None:
    payload = json.loads((fixtures / "npi_registry_response.json").read_text())
    record = leie(
        last_name="SAMPLE", first_name="TERRY", middle_name="Q", state="MO", city="ST LOUIS"
    )
    result = decide(record, cands(*payload["results"]), NAME_STATE)
    assert result.confidence == HIGH
    assert result.best is not None and result.best.city and result.best.middle == "match"


# --- confidence levels -----------------------------------------------------------------------


def test_high_unique_exact_name_in_state_with_corroboration() -> None:
    result = decide(leie(), cands(person("1000000001", "ALEX", "SAMPLE")), NAME_STATE)
    assert result.confidence == HIGH
    assert result.matched_npi == "1000000001"
    assert "city matches" in result.reason


def test_medium_when_nothing_corroborates() -> None:
    record = leie(city="ELSEWHERE", general_category="BUS OWNER/EXEC", specialty="CONSULTING FIRM")
    result = decide(record, cands(person("1000000001", "ALEX", "SAMPLE")), NAME_STATE)
    assert result.confidence == MEDIUM


def test_medium_when_middle_initial_conflicts_but_specialty_fits() -> None:
    # Seen in real data: LEIE middle name ANN, registry KORA, same counselor, correct NPI.
    record = leie(
        middle_name="ANN",
        city="ELSEWHERE",
        general_category="BUS OWNER/EXEC",
        specialty="COUNSELING CENTER",
    )
    c = person(
        "1000000001",
        "ALEX",
        "SAMPLE",
        middle="KORA",
        taxonomy="101YM0800X",
        desc="Counselor, Mental Health",
    )
    result = decide(record, cands(c), NAME_STATE)
    assert result.confidence == MEDIUM
    assert result.best is not None and result.best.middle == "conflict"


def test_low_when_two_candidates_cannot_be_told_apart() -> None:
    result = decide(
        leie(),
        cands(person("1000000001", "ALEX", "SAMPLE"), person("1000000002", "ALEX", "SAMPLE")),
        NAME_STATE,
    )
    assert result.confidence == LOW
    assert result.name_matches == 2


def test_medium_when_best_of_several_is_clearly_separated() -> None:
    record = leie(middle_name="J")
    best = person("1000000002", "ALEX", "SAMPLE", middle="JORDAN")
    other = person(
        "1000000001",
        "ALEX",
        "SAMPLE",
        middle="B",
        city="PEORIA",
        taxonomy="163W00000X",
        desc="Registered Nurse",
    )
    result = decide(record, cands(other, best), NAME_STATE)
    assert result.confidence == MEDIUM
    assert result.matched_npi == "1000000002"


def test_low_when_specialty_conflicts() -> None:
    c = person(
        "1000000001",
        "ALEX",
        "SAMPLE",
        city="PEORIA",
        taxonomy="163W00000X",
        desc="Registered Nurse",
    )
    result = decide(leie(), cands(c), NAME_STATE)
    assert result.confidence == LOW


def test_business_owner_label_is_not_evidence_against_a_profession() -> None:
    # A physician assistant who owns a DME company: LEIE's specialty is the business type.
    record = leie(general_category="BUS OWNER/EXEC", specialty="DME - GENERAL")
    c = person("1000000001", "ALEX", "SAMPLE", taxonomy="363AS0400X", desc="PA, Surgical")
    result = decide(record, cands(c), NAME_STATE)
    assert result.best is not None and result.best.specialty == "unknown"
    assert result.confidence == HIGH  # unique, in state, city matches


def test_low_when_result_page_is_full() -> None:
    result = decide(
        leie(), cands(person("1000000001", "ALEX", "SAMPLE")), NAME_STATE, truncated=True
    )
    assert result.confidence == LOW


def test_none_when_api_returns_only_other_people() -> None:
    # The API's last_name search also matches other names; the local re-check drops them.
    result = decide(leie(), cands(person("1000000001", "ALEX", "SAMPLES")), NAME_STATE)
    assert result.confidence == NONE
    assert result.matched_npi is None
    assert "none with a matching name" in result.reason


def test_nationwide_match_is_at_most_medium() -> None:
    record = leie(state="FL", city="MIAMI", middle_name="J")
    c = person("1000000001", "ALEX", "SAMPLE", middle="J")
    result = decide(record, cands(c), NAME_ONLY)
    assert result.confidence == MEDIUM  # exact name, middle + specialty, but another state
    result = decide(leie(state="FL", city="MIAMI"), cands(c), NAME_ONLY)
    assert result.confidence == LOW


def test_to_row_has_the_result_table_columns() -> None:
    row = decide(leie(), cands(person("1000000001", "ALEX", "SAMPLE")), NAME_STATE).to_row()
    assert row["confidence"] == HIGH and row["state_match"] is True
    assert json.loads(row["candidates_json"])[0]["npi"] == "1000000001"


# --- client: cache, throttle, budget, fallback -----------------------------------------------


class FakeRegistry:
    """httpx transport that answers from a dict keyed by (last, first, state)."""

    def __init__(self, answers: dict[tuple[str, str, str | None], list[dict[str, Any]]]) -> None:
        self.answers = answers
        self.requests: list[dict[str, str]] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        params = dict(request.url.params)
        self.requests.append(params)
        assert params["enumeration_type"] == "NPI-1" and params["limit"] == "200"
        results = self.answers.get(
            (params["last_name"], params["first_name"], params.get("state")), []
        )
        return httpx.Response(200, json={"result_count": len(results), "results": results})


class FakeClock:
    def __init__(self) -> None:
        self.now = 100.0
        self.slept: list[float] = []

    def clock(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.now += seconds


def make_client(fake: Any, cache: DictCache | None = None, **kw: Any) -> NpiRegistryClient:
    clock = kw.pop("fake_clock", FakeClock())
    return NpiRegistryClient(
        httpx.Client(transport=httpx.MockTransport(fake)),
        cache if cache is not None else DictCache(),
        sleep=clock.sleep,
        clock=clock.clock,
        **kw,
    )


def test_query_key_is_stable_and_depends_on_every_parameter() -> None:
    a = RegistryQuery("Sample", "Alex", "il")
    assert a.key == RegistryQuery("SAMPLE", "ALEX", "IL").key
    assert a.key != RegistryQuery("SAMPLE", "ALEX").key
    assert a.params()["state"] == "IL" and a.params()["last_name"] == "SAMPLE"
    assert RegistryQuery("O'Neil (Jr.)", "Ann-Marie").params()["last_name"] == "O'NEIL JR"


def test_match_record_uses_state_search_then_cache() -> None:
    fake = FakeRegistry({("SAMPLE", "ALEX", "IL"): [person("1000000001", "ALEX", "SAMPLE")]})
    cache = DictCache()
    client = make_client(fake, cache)
    first = match_record(leie(), client)
    second = match_record(leie(), client)
    assert first.confidence == second.confidence == HIGH
    assert len(fake.requests) == 1 and client.api_calls == 1 and client.cache_hits == 1
    assert list(cache.entries) == first.query_keys


def test_match_record_falls_back_to_nationwide_search() -> None:
    fake = FakeRegistry(
        {("SAMPLE", "ALEX", None): [person("1000000001", "ALEX", "SAMPLE", middle="J")]}
    )
    result = match_record(leie(state="FL", city="MIAMI", middle_name="J"), make_client(fake))
    assert [r.get("state") for r in fake.requests] == ["FL", None]
    assert result.strategy == NAME_ONLY and result.confidence == MEDIUM
    assert len(result.query_keys) == 2


def test_match_record_skips_unknown_state_and_missing_names() -> None:
    fake = FakeRegistry({})
    client = make_client(fake)
    assert match_record(leie(first_name=None), client).strategy == NOT_SEARCHABLE
    match_record(leie(state="XX"), client)
    assert [r.get("state") for r in fake.requests] == [None]  # straight to nationwide


def test_impostor_view_hides_the_true_person() -> None:
    # With the true NPI hidden, the only same-name person left is someone else: any match is wrong.
    fake = FakeRegistry(
        {
            ("SAMPLE", "ALEX", "IL"): [
                person("1000000001", "ALEX", "SAMPLE"),
                person("1000000002", "ALEX", "SAMPLE", city="PEORIA"),
            ]
        }
    )
    client = make_client(fake)
    assert match_record(leie(), client).confidence == LOW  # two candidates, ambiguous
    impostor = match_record(leie(), reg.HiddenNpiView(client, "1000000001"))
    assert impostor.matched_npi == "1000000002"  # a wrong person, and the test counts it
    # A same-name, same-state stranger in the same specialty passes as 'high': the failure mode
    # the impostor test measures, and why its false-match rate decides what may feed labels.
    assert impostor.confidence == HIGH
    assert client.api_calls == 1  # the hidden view reuses the cache


def test_throttle_spaces_requests_at_the_configured_rate() -> None:
    clock = FakeClock()
    fake = FakeRegistry({})
    client = make_client(fake, qps=2.0, fake_clock=clock)
    for last in ("ADAMS", "BAKER", "CLARK"):
        client.search(RegistryQuery(last, "A", "IL"))
    assert clock.slept == [0.5, 0.5]
    assert len(fake.requests) == 3


def test_budget_stops_api_calls_but_not_cache_hits() -> None:
    fake = FakeRegistry({})
    client = make_client(fake, max_api_calls=1)
    client.search(RegistryQuery("A", "B", "IL"))
    client.search(RegistryQuery("A", "B", "IL"))  # cached: allowed
    with pytest.raises(BudgetExhausted):
        client.search(RegistryQuery("C", "D", "IL"))


def test_error_payload_is_counted_and_cached() -> None:
    def transport(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"Errors": [{"description": "bad input"}]})

    cache = DictCache()
    client = make_client(transport, cache)
    payload = client.search(RegistryQuery("A", "B", "IL"))
    assert payload["Errors"] and client.api_errors == 1 and len(cache.entries) == 1
    assert reg.candidates_from(payload) == []


def test_retries_on_429_then_succeeds(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(http.get.retry, "wait", wait_none())  # type: ignore[attr-defined]
    calls = {"n": 0}

    def transport(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] < 3:
            return httpx.Response(429)
        return httpx.Response(200, json={"result_count": 0, "results": []})

    client = make_client(transport)
    assert client.search(RegistryQuery("A", "B", "IL")) == {"result_count": 0, "results": []}
    assert calls["n"] == 3 and client.api_calls == 1
