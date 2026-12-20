"""Deterministic checks behind the AI features: numbers, verdict language, the brief checker."""

from __future__ import annotations

import pytest

from mpr_ai.brief.checker import Citation, Sentence, check_brief, check_sentence
from mpr_ai.brief.facts import Fact
from mpr_ai.guard import verdict_language
from mpr_ai.llm import LLMCall
from mpr_ai.numbers import MONEY, NUMBER, PERCENT, YEAR, Value, find_numbers, unsupported
from mpr_ai.rag.retrieve import Passage


@pytest.mark.parametrize(
    ("text", "allowed", "bad"),
    [
        ("Payment was $1.2 million in 2024.", [Value(1_234_567, MONEY), Value(2024, YEAR)], []),
        ("Payment was $1.3 million.", [Value(1_234_567, MONEY)], ["$1.3 million"]),
        ("Payment was $1,234,567.", [Value(1_234_567.4, MONEY)], []),
        ("Payment was $1,234,568.", [Value(1_234_567.4, MONEY)], ["$1,234,568"]),
        ("It fell 82% from 2023.", [Value(-82.4, PERCENT), Value(2023, YEAR)], []),
        ("It fell 83% from 2023.", [Value(-82.4, PERCENT), Value(2023, YEAR)], ["83%"]),
        ("It fell 82% in 2022.", [Value(-82.4, PERCENT), Value(2023, YEAR)], ["2022"]),
        ("At the 99th percentile.", [Value(99.6, NUMBER)], []),
        ("About 13,000 providers.", [Value(12_968, NUMBER)], []),
        ("About 14,000 providers.", [Value(12_968, NUMBER)], ["14,000"]),
        ("A z-score of 4.1.", [Value(4.12, NUMBER)], []),
        ("82 percent of payment.", [Value(1_234_567, MONEY)], ["82 percent"]),
        ("$82 per visit.", [Value(82, PERCENT)], ["$82"]),  # money only matches money
        ("Down 70-87% from the year before.", [Value(-70, PERCENT), Value(-87, PERCENT)], []),
        ("Section 1128B(b) applies.", [], []),  # an identifier, not a number
        ("No numbers here.", [], []),
    ],
)
def test_numbers_must_round_to_an_allowed_value(
    text: str, allowed: list[Value], bad: list[str]
) -> None:
    assert unsupported(text, allowed) == bad


def test_number_kinds() -> None:
    kinds = {n.text: n.kind for n in find_numbers("$5K, 12%, 3rd, 2024, 1,500 and 2.5")}
    assert kinds == {"$5K": "money", "12%": "percent", "3rd": "ordinal", "2024": "year",
                     "1,500": "number", "2.5": "number"}  # fmt: skip


@pytest.mark.parametrize(
    "sentence",
    [
        "The provider committed fraud.",
        "This provider is guilty of overbilling.",
        "The provider engaged in health care fraud.",
        "The billing proves the provider was dishonest.",
        "This is evidence of fraud.",
        "The provider fraudulently billed Medicare.",
        "The provider defrauded Medicare.",
    ],
)
def test_verdict_language_is_caught(sentence: str) -> None:
    assert verdict_language(sentence)


@pytest.mark.parametrize(
    "sentence",
    [
        "OIG warns that paying for referrals can violate the anti-kickback statute.",
        "Investigators could review claims for services billed at the highest levels.",
        "Special Fraud Alerts describe fraudulent telemarketing schemes by suppliers.",
        "The provider ranks in the top 1% of risk scores.",
    ],
)
def test_neutral_language_passes(sentence: str) -> None:
    assert verdict_language(sentence) is None


FACTS = [
    Fact("F1", "risk", "Risk tier for 2024: high. Rank 7 of 1,296,739 providers scored.",
         [Value(2024, YEAR), Value(7, NUMBER), Value(1_296_739, NUMBER)]),
    Fact("F2", "billing", "Billing in 2024: Medicare payment $412,345; payment down 61.2% from 2023.",
         [Value(2024, YEAR), Value(412_345.2, MONEY), Value(-61.2, PERCENT), Value(2023, YEAR)]),
]  # fmt: skip
PASSAGE = Passage(
    "d#0001", "d", "Special Fraud Alert", "https://oig.hhs.gov/x.pdf", "2014-06-25",
    "special-fraud-alert", 3,
    "Payments to physicians that are tied to the volume of tests ordered are suspect under the "
    "anti-kickback statute.",
    0.8, pid="P1",
)  # fmt: skip
FACT_MAP = {f.id: f for f in FACTS}
PASSAGE_MAP = {"P1": PASSAGE}


def verdict(s: Sentence) -> tuple[bool, str]:
    v = check_sentence(s, FACT_MAP, PASSAGE_MAP)
    return v.kept, v.reason


def test_supported_sentences_are_kept() -> None:
    assert verdict(
        Sentence("summary", "The provider is in the high tier, rank 7 of 1,296,739.", ["F1"])
    ) == (True, "")
    assert verdict(Sentence("billing", "Payment fell 61% to about $412,000 in 2024.", ["F2"])) == (
        True,
        "",
    )
    quote = Citation("P1", "tied to the volume of tests ordered are suspect")
    assert verdict(
        Sentence(
            "guidance",
            "OIG calls payments tied to the volume of tests ordered suspect.",
            [],
            [quote],
        )
    ) == (True, "")


def test_planted_errors_are_removed() -> None:
    # wrong number
    assert verdict(Sentence("billing", "Payment fell 71% in 2024.", ["F2"])) == (
        False,
        "number not in the cited sources",
    )
    # right number, wrong fact cited
    assert (
        verdict(Sentence("billing", "Payment fell 61.2% in 2024.", ["F1"]))[1]
        == "number not in the cited sources"
    )
    # unknown citation
    assert verdict(Sentence("summary", "The provider ranks high.", ["F9"]))[1] == "unknown citation"
    # no citation at all
    assert verdict(Sentence("summary", "The provider ranks high.", []))[1] == "no source"
    # fabricated quote
    fake = Citation("P1", "physicians must never order more than ten tests")
    assert verdict(Sentence("guidance", "OIG limits physicians to ten tests.", [], [fake]))[1] in (
        "quote not in the cited passage",
        "number not in the cited sources",
    )
    # a real quote pinned on an unrelated claim
    real = Citation("P1", "tied to the volume of tests ordered are suspect")
    assert (
        verdict(Sentence("guidance", "Hospices must screen staff every year.", [], [real]))[1]
        == "sentence does not match its quote"
    )
    # too-short quote
    assert (
        verdict(Sentence("guidance", "Payments are suspect.", [], [Citation("P1", "are suspect")]))[
            1
        ]
        == "quote missing or wrong length"
    )
    # verdict language
    assert (
        verdict(Sentence("summary", "The provider committed fraud in 2024.", ["F1"]))[1]
        == "verdict language"
    )


def test_quote_matching_ignores_case_spacing_and_quote_styles() -> None:
    quote = Citation("P1", "PAYMENTS TO PHYSICIANS that  are tied to the volume")
    assert verdict(
        Sentence(
            "guidance", "OIG flags payments to physicians tied to the volume of tests.", [], [quote]
        )
    )[0]


def test_check_brief_keeps_order_and_reasons() -> None:
    sentences = [
        Sentence("summary", "The provider is in the high tier.", ["F1"]),
        Sentence("billing", "Payment fell 90%.", ["F2"]),
    ]
    out = check_brief(sentences, FACTS, [PASSAGE])
    assert [v.kept for v in out] == [True, False]
    assert out[1].detail.startswith("90%")


def test_llm_cost_uses_the_price_table() -> None:
    call = LLMCall("x", "claude-haiku-5-5", input_tokens=1_000_000, output_tokens=100_000,
                   cache_read_tokens=1_000_000)  # fmt: skip
    # 1M in x $0.10 + 100k out x $0.50 + 1M cached x $0.01
    assert float(call.cost_usd) == pytest.approx(0.10 + 0.05 + 0.01)
