"""Score NPI Registry candidates against one LEIE exclusion and decide a confidence level.

Rules (MATCHER_VERSION below changes whenever they do):

1. A candidate is considered only if its name matches: last name and first name, compared
   without punctuation, spaces or accents, against its current name or any former/other name
   (the API's last_name search also returns other-name matches, so the check is redone here).
   'exact' = both equal; 'partial' = a shared surname part, or a first name that is a prefix or
   first word of the other ("MARY ANN" vs "MARY"); anything else is dropped.
2. Evidence for each remaining candidate:
   - state: any of its addresses, practice locations or license states is the LEIE state
   - city: one of its addresses is in the LEIE city (and state)
   - middle initial: match, conflict (both present and different) or unknown
   - specialty: LEIE GENERAL/SPECIALTY family vs taxonomy family: match, conflict or unknown.
     When LEIE describes a business role ("BUS OWNER/EXEC" + "DME - GENERAL"), the label is
     the business type, not the profession, so a mismatch is 'unknown' instead of 'conflict'.
3. Confidence:
   - high:   searched by name + state; exactly one candidate passes the name check; exact name,
             state matches; no conflict; at least one corroboration (middle, city or specialty).
   - medium: the same but with nothing corroborating; or one conflict outweighed by a
             corroboration; or several candidates where the best has two corroborations, no
             conflict, and every other candidate has none; or a nationwide (no state) search with
             one exact-name candidate and two corroborations.
   - low:    any other case with at least one name match (ambiguous, partial name, conflicts).
   - none:   no candidate passes the name check, or the record can't be searched.
   Only 'high' (and NPIs LEIE gives itself) may create labels.
"""

from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import asdict, dataclass, field
from typing import Any

from mpr_pipeline.matching.specialty import (
    compare_families,
    is_business_role,
    leie_families,
    taxonomy_families,
)

MATCHER_VERSION = "m2-2026.12.2"

HIGH, MEDIUM, LOW, NONE = "high", "medium", "low", "none"
NAME_STATE, NAME_ONLY, NOT_SEARCHABLE = "name_state", "name_only", "not_searchable"

_SUFFIXES = {"JR", "SR", "II", "III", "IV", "V"}
_CITY_WORDS = {"ST": "SAINT", "STE": "SAINTE", "FT": "FORT", "MT": "MOUNT"}


def name_tokens(value: str | None) -> list[str]:
    """'O'Brien-Smith Jr.' -> ['O', 'BRIEN', 'SMITH']: ASCII, upper case, no suffixes."""
    if not value:
        return []
    text = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode().upper()
    tokens = re.sub(r"[^A-Z ]", " ", text).split()
    return [t for t in tokens if t not in _SUFFIXES]


def compact(value: str | None) -> str:
    return "".join(name_tokens(value))


def city_key(value: str | None) -> str:
    return "".join(_CITY_WORDS.get(t, t) for t in name_tokens(value))


def last_name_level(leie: str | None, candidate: str | None) -> str:
    a, b = compact(leie), compact(candidate)
    if not a or not b:
        return NONE
    if a == b:
        return "exact"
    parts_a = {t for t in name_tokens(leie) if len(t) >= 3}
    parts_b = {t for t in name_tokens(candidate) if len(t) >= 3}
    return "partial" if parts_a & parts_b else NONE


def first_name_level(leie: str | None, candidate: str | None) -> str:
    a, b = compact(leie), compact(candidate)
    if not a or not b:
        return NONE
    if a == b:
        return "exact"
    ta, tb = name_tokens(leie), name_tokens(candidate)
    if ta[0] == tb[0]:
        return "partial"
    short, long_ = sorted((a, b), key=len)
    return "partial" if long_.startswith(short) else NONE


def initial(value: str | None) -> str:
    c = compact(value)
    return c[:1]


@dataclass(frozen=True)
class LeieRecord:
    exclusion_id: str
    last_name: str | None
    first_name: str | None
    middle_name: str | None = None
    state: str | None = None
    city: str | None = None
    general_category: str | None = None
    specialty: str | None = None


@dataclass(frozen=True)
class PersonName:
    first: str | None
    middle: str | None
    last: str | None


@dataclass(frozen=True)
class Candidate:
    npi: str
    names: tuple[PersonName, ...]
    states: frozenset[str]
    cities: frozenset[tuple[str, str]]
    taxonomy_codes: tuple[str, ...]
    primary_taxonomy: str | None
    credential: str | None = None
    enumeration_date: str | None = None

    @classmethod
    def from_api(cls, result: dict[str, Any]) -> Candidate:
        basic = result.get("basic") or {}
        names = [
            PersonName(basic.get("first_name"), basic.get("middle_name"), basic.get("last_name"))
        ]
        for other in result.get("other_names") or []:
            if other.get("last_name") or other.get("first_name"):
                names.append(
                    PersonName(
                        other.get("first_name") or basic.get("first_name"),
                        other.get("middle_name"),
                        other.get("last_name") or basic.get("last_name"),
                    )
                )
        addresses = list(result.get("addresses") or []) + list(
            result.get("practiceLocations") or []
        )
        states = {(a.get("state") or "").upper() for a in addresses}
        cities = {
            (city_key(a.get("city")), (a.get("state") or "").upper())
            for a in addresses
            if a.get("city")
        }
        taxonomies = list(result.get("taxonomies") or [])
        states |= {(t.get("state") or "").upper() for t in taxonomies}
        states.discard("")
        primary = next((t for t in taxonomies if t.get("primary")), None) or (
            taxonomies[0] if taxonomies else None
        )
        return cls(
            npi=str(result.get("number", "")),
            names=tuple(names),
            states=frozenset(states),
            cities=frozenset(cities),
            taxonomy_codes=tuple(t.get("code", "") for t in taxonomies if t.get("code")),
            primary_taxonomy=primary.get("desc") if primary else None,
            credential=basic.get("credential"),
            enumeration_date=basic.get("enumeration_date"),
        )

    @property
    def display_name(self) -> str:
        n = self.names[0]
        return " ".join(x for x in (n.first, n.middle, n.last) if x)


@dataclass
class CandidateScore:
    npi: str
    display_name: str
    taxonomy: str | None
    name_level: str  # exact | partial | none
    middle: str  # match | conflict | unknown
    state: bool
    city: bool
    specialty: str  # match | conflict | unknown
    score: float = 0.0

    @property
    def corroborations(self) -> int:
        return int(self.middle == "match") + int(self.city) + int(self.specialty == "match")

    @property
    def conflicts(self) -> int:
        return int(self.middle == "conflict") + int(self.specialty == "conflict")

    def evidence(self) -> str:
        parts = [f"{self.name_level} name"]
        parts.append("state matches" if self.state else "state differs")
        if self.city:
            parts.append("city matches")
        if self.middle != "unknown":
            parts.append(f"middle initial {'matches' if self.middle == 'match' else 'differs'}")
        if self.specialty != "unknown":
            parts.append(
                f"taxonomy {self.taxonomy!r} {'fits' if self.specialty == 'match' else 'does not fit'}"
            )
        return ", ".join(parts)


@dataclass
class MatchResult:
    exclusion_id: str
    matched_npi: str | None
    confidence: str
    strategy: str
    candidates_returned: int
    name_matches: int
    reason: str
    best: CandidateScore | None = None
    candidates: list[CandidateScore] = field(default_factory=list)
    query_keys: list[str] = field(default_factory=list)
    truncated: bool = False

    def to_row(self) -> dict[str, Any]:
        best = self.best
        return {
            "exclusion_id": self.exclusion_id,
            "matched_npi": self.matched_npi,
            "confidence": self.confidence,
            "strategy": self.strategy,
            "candidates_returned": self.candidates_returned,
            "name_matches": self.name_matches,
            "name_match": best.name_level if best else None,
            "middle_match": best.middle if best else None,
            "state_match": best.state if best else None,
            "city_match": best.city if best else None,
            "specialty_match": best.specialty if best else None,
            "candidate_name": best.display_name if best else None,
            "candidate_taxonomy": best.taxonomy if best else None,
            "reason": self.reason,
            "query_keys": ",".join(self.query_keys),
            "candidates_json": json.dumps([asdict(c) for c in self.candidates[:20]]),
            "matcher_version": MATCHER_VERSION,
        }


def score_candidate(record: LeieRecord, candidate: Candidate) -> CandidateScore:
    best_level, best_name = NONE, candidate.names[0]
    rank = {"exact": 2, "partial": 1, NONE: 0}
    for name in candidate.names:
        last = last_name_level(record.last_name, name.last)
        first = first_name_level(record.first_name, name.first)
        if last == NONE or first == NONE:
            continue
        level = "exact" if last == first == "exact" else "partial"
        if rank[level] > rank[best_level]:
            best_level, best_name = level, name
    leie_mid, cand_mid = initial(record.middle_name), initial(best_name.middle)
    middle = (
        "unknown"
        if not leie_mid or not cand_mid
        else ("match" if leie_mid == cand_mid else "conflict")
    )
    state = bool(record.state) and (record.state or "").upper() in candidate.states
    city = bool(record.city and record.state) and (
        (city_key(record.city), (record.state or "").upper()) in candidate.cities
    )
    specialty = compare_families(
        leie_families(record.general_category, record.specialty),
        taxonomy_families(candidate.taxonomy_codes),
    )
    if specialty == "conflict" and is_business_role(record.general_category, record.specialty):
        specialty = "unknown"
    s = CandidateScore(
        npi=candidate.npi,
        display_name=candidate.display_name,
        taxonomy=candidate.primary_taxonomy,
        name_level=best_level,
        middle=middle,
        state=state,
        city=city,
        specialty=specialty,
    )
    s.score = (
        {"exact": 4, "partial": 1, NONE: 0}[best_level]
        + 2 * state
        + city
        + {"match": 1, "conflict": -2, "unknown": 0}[middle]
        + {"match": 1, "conflict": -1, "unknown": 0}[specialty]
    )
    return s


def decide(
    record: LeieRecord,
    candidates: list[Candidate],
    strategy: str,
    *,
    truncated: bool = False,
    query_keys: list[str] | None = None,
) -> MatchResult:
    """Pick the best candidate and a confidence level, following the rules in the module docstring."""
    scores = [score_candidate(record, c) for c in candidates]
    passing = sorted((s for s in scores if s.name_level != NONE), key=lambda s: (-s.score, s.npi))
    base = {
        "exclusion_id": record.exclusion_id,
        "strategy": strategy,
        "candidates_returned": len(candidates),
        "name_matches": len(passing),
        "candidates": passing,
        "query_keys": query_keys or [],
        "truncated": truncated,
    }
    if not passing:
        reason = (
            "no candidates returned"
            if not candidates
            else f"{len(candidates)} returned, none with a matching name"
        )
        return MatchResult(matched_npi=None, confidence=NONE, reason=reason, **base)  # type: ignore[arg-type]

    best, others = passing[0], passing[1:]
    unique = len(passing) == 1 and not truncated
    exact_in_state = best.name_level == "exact" and best.state
    where = f"in {record.state}" if strategy == NAME_STATE else "nationwide"
    count = f"{len(passing)}{'+' if truncated else ''} name match{'es' if len(passing) != 1 else ''} {where}"

    in_state_unique = strategy == NAME_STATE and unique and exact_in_state
    is_high = in_state_unique and best.conflicts == 0 and best.corroborations >= 1
    medium_unique = in_state_unique and (
        best.conflicts == 0 or (best.conflicts == 1 and best.corroborations >= 1)
    )
    medium_separated = (
        strategy == NAME_STATE
        and not unique
        and not truncated
        and exact_in_state
        and best.conflicts == 0
        and best.corroborations >= 2
        and all(o.corroborations == 0 or o.conflicts > 0 for o in others)
    )
    medium_nationwide = (
        strategy == NAME_ONLY
        and unique
        and best.name_level == "exact"
        and best.conflicts == 0
        and best.corroborations >= 2
    )
    if is_high:
        confidence = HIGH
    elif medium_unique or medium_separated or medium_nationwide:
        confidence = MEDIUM
    else:
        confidence = LOW

    return MatchResult(
        matched_npi=best.npi,
        confidence=confidence,
        reason=f"{count}; best {best.npi}: {best.evidence()}",
        best=best,
        **base,  # type: ignore[arg-type]
    )


def not_searchable(record: LeieRecord, why: str) -> MatchResult:
    return MatchResult(
        exclusion_id=record.exclusion_id,
        matched_npi=None,
        confidence=NONE,
        strategy=NOT_SEARCHABLE,
        candidates_returned=0,
        name_matches=0,
        reason=why,
    )
