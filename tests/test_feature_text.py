"""Feature sentences: formats, missing values, and every catalog template renders."""

from __future__ import annotations

import math

import pytest

from mpr_ml.feature_text import (
    describe,
    format_value,
    load_catalog,
    notable_peer_comparisons,
    ordinal,
    render,
)

CATALOG = load_catalog()

SAMPLE_VALUE = {
    "text": "x",
    "flag": True,
    "count": 1234.0,
    "money": 179.27,
    "ratio": 2.61,
    "number": 1.21,
    "share": 0.2,
    "pct": 27.0,
    "change": 0.15,
    "z": 2.27,
    "pctl": 0.97,
}


def test_catalog_has_every_format_known_and_a_sentence() -> None:
    assert len(CATALOG) == 89
    for spec in CATALOG.values():
        assert spec.format in SAMPLE_VALUE, spec.feature
        assert spec.sentence.endswith("."), spec.feature


@pytest.mark.parametrize("name", sorted(CATALOG))
def test_every_template_renders(name: str) -> None:
    spec = CATALOG[name]
    row = {"specialty": "Internal Medicine", "state": "IL", "data_year": 2022}
    row[name] = SAMPLE_VALUE[spec.format]
    sentence = render(spec, row)
    assert sentence and "{" not in sentence


@pytest.mark.parametrize(
    ("fmt", "value", "expected"),
    [
        ("money", 179.27, {"value": "$179"}),
        ("money", 9.5, {"value": "$9.50"}),
        ("count", 1234.4, {"value": "1,234"}),
        ("share", 0.2, {"value": "20%"}),
        ("pct", 27.0, {"value": "27%"}),
        ("pctl", 0.97, {"value": "97th"}),
        ("pctl", 1.0, {"value": "100th"}),
        ("flag", False, {"value": "no"}),
        ("z", -1.84, {"value": "-1.8", "abs": "1.8", "direction": "below"}),
        ("change", 0.153, {"value": "+15%", "abs": "15%", "direction": "up"}),
    ],
)
def test_format_value(fmt: str, value: object, expected: dict[str, str]) -> None:
    assert format_value(fmt, value) == expected


def test_ordinal() -> None:
    assert [ordinal(n) for n in (1, 2, 3, 11, 12, 13, 21, 97, 100)] == [
        "1st",
        "2nd",
        "3rd",
        "11th",
        "12th",
        "13th",
        "21st",
        "97th",
        "100th",
    ]


def test_sentences_read_naturally() -> None:
    row = {
        "specialty": "Internal Medicine",
        "state": "IL",
        "data_year": 2022,
        "pay_per_bene": 1833.33,
        "pay_per_bene_z_spec_state": 2.27,
        "payment_yoy": -0.25,
    }
    assert describe(row, CATALOG, ["pay_per_bene", "pay_per_bene_z_spec_state", "payment_yoy"]) == [
        "Medicare paid $1,833 per beneficiary.",
        "Payment per beneficiary was 2.3 standard deviations above the average for "
        "Internal Medicine providers in IL.",
        "Medicare payment was down 25% from the year before.",
    ]


def test_missing_values_give_no_sentence() -> None:
    row = {"specialty": "X", "state": "IL", "payment_yoy": None, "dual_share": math.nan}
    assert describe(row, CATALOG, ["payment_yoy", "dual_share"]) == []


def test_notable_prefers_state_level_and_largest_deviation() -> None:
    row = {
        "specialty": "Internal Medicine",
        "state": "IL",
        "pay_per_bene_z_spec_state": 3.1,
        "pay_per_bene_z_spec": 2.0,
        "services_per_bene_z_spec": -2.5,  # no state-level value: national is used
        "benes_z_spec_state": 0.4,  # too ordinary to mention
    }
    sentences = notable_peer_comparisons(row, CATALOG)
    assert len(sentences) == 2
    assert sentences[0].startswith("Payment per beneficiary was 3.1 standard deviations above")
    assert "2.5 standard deviations below the national average" in sentences[1]
