"""The computed facts a brief may use, built deterministically from the serving tables.

Each fact is a short sentence with an id (F1, F2, ...) plus the exact values behind its numbers.
The LLM sees only these sentences and the guidance passages; the checker accepts a number in a
brief sentence only if it is a correct rounding of a value in a fact that sentence cites.

No name, NPI, address or city goes to the LLM: the brief calls the provider "the provider".
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import Engine, text

from mpr_ai.numbers import COUNT, MONEY, NUMBER, PERCENT, YEAR, Value

DISCLAIMER = "A risk tier is a prioritization for investigators, not a fraud verdict."


@dataclass
class Fact:
    id: str
    topic: str
    text: str
    values: list[Value] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "topic": self.topic,
            "text": self.text,
            "values": [{"value": v.value, "kind": v.kind} for v in self.values],
        }


@dataclass
class ProviderData:
    npi: str
    risk: dict[str, Any] | None
    years: list[dict[str, Any]]
    history: list[dict[str, Any]]
    peers: dict[str, dict[str, Any]]  # state code or 'ALL' -> peer_groups row


def load_provider(engine: Engine, npi: str) -> ProviderData:
    with engine.connect() as conn:
        risk = (
            conn.execute(text("select * from serving.provider_risk where npi = :npi"), {"npi": npi})
            .mappings()
            .first()
        )
        years = (
            conn.execute(
                text("select * from serving.provider_years where npi = :npi order by data_year"),
                {"npi": npi},
            )
            .mappings()
            .all()
        )
        history = (
            conn.execute(
                text(
                    "select data_year, percentile, tier, rank, n_scored, model_version "
                    "from serving.provider_scores where npi = :npi order by data_year"
                ),
                {"npi": npi},
            )
            .mappings()
            .all()
        )
        risk_d = dict(risk) if risk else None
        peers: dict[str, dict[str, Any]] = {}
        if risk_d:
            rows = (
                conn.execute(
                    text(
                        "select * from serving.peer_groups where data_year = :y and specialty = :s "
                        "and state in (:st, 'ALL')"
                    ),
                    {"y": risk_d["data_year"], "s": risk_d["specialty"], "st": risk_d["state"]},
                )
                .mappings()
                .all()
            )
            peers = {r["state"]: dict(r) for r in rows}
    return ProviderData(npi, risk_d, [dict(y) for y in years], [dict(h) for h in history], peers)


def _ok(v: Any) -> bool:
    return v is not None and not (isinstance(v, float) and not math.isfinite(v))


def money(v: float, cents: bool = False) -> str:
    return f"${v:,.2f}" if cents else f"${v:,.0f}"


def count(v: float) -> str:
    return f"{v:,.0f}"


def change(fraction: float) -> str:
    pct = fraction * 100
    return f"{'up' if pct >= 0 else 'down'} {abs(pct):.1f}%"


def top_share(rank: int, n: int) -> str:
    share = rank / n * 100
    return f"{share:.2g}%" if share < 1 else f"{share:.1f}%"


class FactList:
    def __init__(self) -> None:
        self.facts: list[Fact] = []

    def add(self, topic: str, text_: str, values: list[Value]) -> None:
        self.facts.append(Fact(f"F{len(self.facts) + 1}", topic, text_, values))


def build_facts(d: ProviderData) -> list[Fact]:
    f = FactList()
    r = d.risk
    if r:
        year, rank, n = int(r["data_year"]), int(r["rank"]), int(r["n_scored"])
        pct = float(r["percentile"])
        f.add(
            "risk",
            f"Risk tier for {year}: {r['tier']}. Rank {rank:,} of {n:,} providers scored "
            f"(risk percentile {pct:.2f}; top {top_share(rank, n)}).",
            [
                Value(year, YEAR),
                Value(rank, COUNT),
                Value(n, COUNT),
                Value(pct, NUMBER),
                Value(rank / n * 100, PERCENT),
            ],
        )
        f.add(
            "tiers",
            "Tiers are set by rank: high is the top 1%, elevated the next 4% (top 5%), low the "
            f"rest. {DISCLAIMER}",
            [Value(1, PERCENT), Value(4, PERCENT), Value(5, PERCENT)],
        )
        reasons = r.get("reasons") or []
        if isinstance(reasons, str):
            reasons = json.loads(reasons)
        for i, reason in enumerate(reasons[:3], start=1):
            f.add(
                "reason",
                f"Model reason {i} of {min(len(reasons), 3)} (largest contribution first): "
                f"{reason['sentence']}",
                [Value(i, COUNT)],
            )
        who = "an organization" if r.get("is_individual") is False else "an individual"
        area = r.get("ruca_class") or "unknown"
        f.add(
            "profile",
            f"The provider is {who} with specialty {r['specialty']} in {r['state']} "
            f"(practice area: {area}).",
            [],
        )
        if r.get("currently_excluded"):
            fraud = (
                "a fraud-related type"
                if r.get("exclusion_fraud_related")
                else "not a fraud-related type"
            )
            f.add(
                "exclusion",
                f"OIG's current exclusion list (LEIE) lists this NPI: excluded on "
                f"{r['excluded_on']}, type {r['exclusion_type']} ({fraud}).",
                [Value(int(str(r["excluded_on"])[:4]), YEAR)] if r.get("excluded_on") else [],
            )
        else:
            f.add("exclusion", "OIG's current exclusion list (LEIE) does not list this NPI.", [])

    prior = {int(h["data_year"]): h for h in d.history}
    history = [f"{y}: {float(h['percentile']):.1f} ({h['tier']})" for y, h in sorted(prior.items())]
    if len(history) > 1:
        f.add(
            "history",
            "Risk percentile by year (tier): " + "; ".join(history) + ".",
            [
                v
                for y, h in sorted(prior.items())
                for v in (Value(y, YEAR), Value(float(h["percentile"]), NUMBER))
            ],
        )

    for y in d.years[-3:]:
        yr = int(y["data_year"])
        items: list[str] = []
        values: list[Value] = [Value(yr, YEAR)]
        if _ok(y.get("payment_amount")):
            items.append(f"Medicare payment {money(y['payment_amount'])}")
            values.append(Value(float(y["payment_amount"]), MONEY))
        if _ok(y.get("benes")):
            items.append(f"{count(y['benes'])} beneficiaries")
            values.append(Value(float(y["benes"]), COUNT))
        if _ok(y.get("services")):
            items.append(f"{count(y['services'])} services")
            values.append(Value(float(y["services"]), COUNT))
        if _ok(y.get("pay_per_bene")):
            items.append(f"payment per beneficiary {money(y['pay_per_bene'], cents=True)}")
            values.append(Value(float(y["pay_per_bene"]), MONEY))
        if _ok(y.get("services_per_bene")):
            items.append(f"services per beneficiary {y['services_per_bene']:.1f}")
            values.append(Value(float(y["services_per_bene"]), NUMBER))
        if _ok(y.get("pay_per_service")):
            items.append(f"payment per service {money(y['pay_per_service'], cents=True)}")
            values.append(Value(float(y["pay_per_service"]), MONEY))
        if _ok(y.get("payment_yoy")):
            items.append(f"payment {change(y['payment_yoy'])} from {yr - 1}")
            values += [Value(float(y["payment_yoy"]) * 100, PERCENT), Value(yr - 1, YEAR)]
        if items:
            f.add("billing", f"Billing in {yr}: " + "; ".join(items) + ".", values)

    latest = d.years[-1] if d.years else None
    if r and latest:
        for scope, label in (
            (r["state"], f"{r['specialty']} providers in {r['state']}"),
            ("ALL", f"{r['specialty']} providers nationally"),
        ):
            p = d.peers.get(scope)
            if not p or not _ok(p.get("pay_per_bene_p50")):
                continue
            yr = int(p["data_year"])
            f.add(
                "peers",
                f"Peers in {yr} ({count(p['providers'])} {label}): median payment per beneficiary "
                f"{money(p['pay_per_bene_p50'], cents=True)}, 90th percentile "
                f"{money(p['pay_per_bene_p90'], cents=True)}; median services per beneficiary "
                f"{p['services_per_bene_p50']:.1f}; median Medicare payment "
                f"{money(p['payment_amount_p50'])}.",
                [
                    Value(yr, YEAR),
                    Value(float(p["providers"]), COUNT),
                    Value(float(p["pay_per_bene_p50"]), MONEY),
                    Value(float(p["pay_per_bene_p90"]), MONEY),
                    Value(float(p["services_per_bene_p50"]), NUMBER),
                    Value(float(p["payment_amount_p50"]), MONEY),
                    Value(90, COUNT),
                ],
            )
        parts, values = [], [Value(int(latest["data_year"]), YEAR)]
        if _ok(latest.get("pay_per_bene_pctl_spec")):
            v = float(latest["pay_per_bene_pctl_spec"]) * 100
            parts.append(
                f"payment per beneficiary at percentile {v:.1f} of its specialty nationally"
            )
            values.append(Value(v, NUMBER))
        if _ok(latest.get("services_per_bene_pctl_spec")):
            v = float(latest["services_per_bene_pctl_spec"]) * 100
            parts.append(f"services per beneficiary at percentile {v:.1f}")
            values.append(Value(v, NUMBER))
        if _ok(latest.get("pay_per_bene_z_spec_state")):
            v = float(latest["pay_per_bene_z_spec_state"])
            parts.append(
                f"payment per beneficiary z-score {v:.1f} versus specialty peers in its state"
            )
            values.append(Value(v, NUMBER))
        if parts:
            f.add(
                "peers",
                f"In {int(latest['data_year'])} the provider's " + "; ".join(parts) + ".",
                values,
            )

    if d.years:
        first, last = int(d.years[0]["data_year"]), int(d.years[-1]["data_year"])
        f.add(
            "data",
            f"Billing data: CMS Medicare Physician & Other Practitioners (Part B fee-for-service), "
            f"{first} to {last} for this provider.",
            [Value(first, YEAR), Value(last, YEAR)],
        )
    return f.facts


def retrieval_query(d: ProviderData, facts: list[Fact]) -> str:
    """What to search the guidance for: the specialty and the model's reasons, without numbers."""
    import re

    specialty = (d.risk or {}).get("specialty") or "Medicare provider"
    reasons = [
        re.sub(r"[\d.,$%]+", "", f.text.split(": ", 1)[-1]) for f in facts if f.topic == "reason"
    ]
    return (
        f"{specialty}: {' '.join(reasons)} Billing risks, improper claims and compliance "
        f"guidance for {specialty}."
    )
