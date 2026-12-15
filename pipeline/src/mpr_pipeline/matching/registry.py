"""NPI Registry API client: query building, a cache keyed by the query, and a polite rate limit.

Facts confirmed with live calls (PLAN.md 3.4): `limit` is capped at 200, a state-only search is
rejected, there is no published rate limit, and a `last_name` search also returns people whose
other or former names match. Invalid input comes back as HTTP 200 with an "Errors" list; that is
cached like any other answer, because asking again gives the same answer.
"""

from __future__ import annotations

import hashlib
import json
import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Protocol

import httpx

from mpr_common import http
from mpr_pipeline.matching.scoring import (
    NAME_ONLY,
    NAME_STATE,
    Candidate,
    LeieRecord,
    MatchResult,
    decide,
    not_searchable,
)

API_URL = "https://npiregistry.cms.hhs.gov/api/"
API_VERSION = "2.1"
PAGE_LIMIT = 200
# States the registry can search by: 50 states, DC and territories. XX (unknown) is not one.
SEARCHABLE_STATES = frozenset(
    [
        "AL",
        "AK",
        "AZ",
        "AR",
        "CA",
        "CO",
        "CT",
        "DE",
        "DC",
        "FL",
        "GA",
        "HI",
        "ID",
        "IL",
        "IN",
        "IA",
        "KS",
        "KY",
        "LA",
        "ME",
        "MD",
        "MA",
        "MI",
        "MN",
        "MS",
        "MO",
        "MT",
        "NE",
        "NV",
        "NH",
        "NJ",
        "NM",
        "NY",
        "NC",
        "ND",
        "OH",
        "OK",
        "OR",
        "PA",
        "RI",
        "SC",
        "SD",
        "TN",
        "TX",
        "UT",
        "VT",
        "VA",
        "WA",
        "WV",
        "WI",
        "WY",
        "PR",
        "GU",
        "VI",
        "AS",
        "MP",
    ]
)


def _query_name(value: str) -> str:
    """Keep what the API accepts in a name: letters, spaces, hyphens and apostrophes."""
    return " ".join(re.sub(r"[^A-Za-z' -]", " ", value).split()).upper()


@dataclass(frozen=True)
class RegistryQuery:
    last_name: str
    first_name: str
    state: str | None = None

    def params(self) -> dict[str, str]:
        p = {
            "version": API_VERSION,
            "enumeration_type": "NPI-1",
            "last_name": _query_name(self.last_name),
            "first_name": _query_name(self.first_name),
            "limit": str(PAGE_LIMIT),
        }
        if self.state:
            p["state"] = self.state.upper()
        return p

    @property
    def key(self) -> str:
        canonical = json.dumps(self.params(), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical.encode()).hexdigest()[:32]


class ResponseCache(Protocol):
    def get(self, key: str) -> dict[str, Any] | None: ...

    def put(self, key: str, params: dict[str, str], payload: dict[str, Any]) -> None: ...


class DictCache:
    """In-memory cache (tests, and the front of the lake/Snowflake cache)."""

    def __init__(self, entries: dict[str, dict[str, Any]] | None = None) -> None:
        self.entries: dict[str, dict[str, Any]] = dict(entries or {})

    def get(self, key: str) -> dict[str, Any] | None:
        return self.entries.get(key)

    def put(self, key: str, params: dict[str, str], payload: dict[str, Any]) -> None:
        self.entries[key] = payload


class BudgetExhausted(Exception):
    """Raised when a run's maximum number of API calls is reached."""


class NpiRegistryClient:
    def __init__(
        self,
        client: httpx.Client,
        cache: ResponseCache,
        *,
        qps: float = 2.0,
        base_url: str = API_URL,
        max_api_calls: int = 0,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if qps <= 0:
            raise ValueError("qps must be positive")
        self._client = client
        self._cache = cache
        self._interval = 1.0 / qps
        self._base_url = base_url
        self._max_api_calls = max_api_calls
        self._sleep = sleep
        self._clock = clock
        self._next_allowed = 0.0
        self.api_calls = 0
        self.cache_hits = 0
        self.api_errors = 0

    def _throttle(self) -> None:
        now = self._clock()
        if now < self._next_allowed:
            self._sleep(self._next_allowed - now)
        self._next_allowed = max(now, self._next_allowed) + self._interval

    def search(self, query: RegistryQuery) -> dict[str, Any]:
        cached = self._cache.get(query.key)
        if cached is not None:
            self.cache_hits += 1
            return cached
        if self._max_api_calls and self.api_calls >= self._max_api_calls:
            raise BudgetExhausted(f"reached the limit of {self._max_api_calls} API calls")
        self._throttle()
        self.api_calls += 1
        payload: dict[str, Any] = http.get(
            self._client, self._base_url, params=query.params()
        ).json()
        if payload.get("Errors"):
            self.api_errors += 1
        self._cache.put(query.key, query.params(), payload)
        return payload


class Registry(Protocol):
    def search(self, query: RegistryQuery) -> dict[str, Any]: ...


class HiddenNpiView:
    """The registry as if one person were missing from it: the impostor test.

    Validation records all have a known NPI, so the right person is always in the registry and a
    unique name match is usually them. Most records we really match never had an NPI. Hiding the
    true NPI recreates that situation: anything the matcher still returns is the wrong person.
    """

    def __init__(self, inner: Registry, hidden_npi: str) -> None:
        self._inner = inner
        self._hidden = hidden_npi

    def search(self, query: RegistryQuery) -> dict[str, Any]:
        payload = self._inner.search(query)
        results = [r for r in payload.get("results") or [] if r.get("number") != self._hidden]
        return {**payload, "results": results}


def candidates_from(payload: dict[str, Any]) -> list[Candidate]:
    return [
        Candidate.from_api(r)
        for r in payload.get("results") or []
        if r.get("enumeration_type", "NPI-1") == "NPI-1"
    ]


def match_record(record: LeieRecord, registry: Registry) -> MatchResult:
    """Search by last + first name + state; if no name matches there, search nationwide.

    A nationwide hit can reach at most 'medium' (see scoring.decide): LEIE addresses are often
    a prison or a new home, so a different state is common, but it is weaker evidence.
    """
    if not record.last_name or not record.first_name:
        return not_searchable(record, "no first or last name to search")
    if len(re.sub(r"[^A-Za-z]", "", record.first_name)) < 1:
        return not_searchable(record, "first name has no letters")

    keys: list[str] = []
    if record.state and record.state.upper() in SEARCHABLE_STATES:
        q = RegistryQuery(record.last_name, record.first_name, record.state)
        keys.append(q.key)
        payload = registry.search(q)
        found = candidates_from(payload)
        result = decide(
            record,
            found,
            NAME_STATE,
            truncated=len(payload.get("results") or []) >= PAGE_LIMIT,
            query_keys=list(keys),
        )
        if result.name_matches > 0:
            return result

    q = RegistryQuery(record.last_name, record.first_name)
    keys.append(q.key)
    payload = registry.search(q)
    return decide(
        record,
        candidates_from(payload),
        NAME_ONLY,
        truncated=len(payload.get("results") or []) >= PAGE_LIMIT,
        query_keys=keys,
    )
