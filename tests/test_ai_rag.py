"""Guidance RAG: catalog discovery, extraction, chunking, retrieval ranking, chart choice."""

from __future__ import annotations

import numpy as np

from mpr_ai.ask.chart import chart_spec
from mpr_ai.embeddings import HashingEmbedder, to_pgvector
from mpr_ai.rag import sources
from mpr_ai.rag.chunk import chunk_pages, sentences
from mpr_ai.rag.extract import first_date, html_pages
from mpr_ai.rag.retrieve import MemoryIndex, Passage, diversify

CATALOG = """
<html><body><nav><a href="/documents/special-fraud-alerts/1/nav.pdf">Nav link</a></nav>
<main>
<h2 data-block-key="a" id="special-fraud-alerts">Special Fraud Alerts</h2>
<h3 data-block-key="b" id="06-25-2014"><b>06-25-2014</b></h3>
<ul><li><a href="/documents/special-fraud-alerts/866/OIG_SFA_Lab.pdf">Special Fraud Alert: Lab Payments</a>
<ul><li><a href="https://www.youtube.com/watch?v=x">Video</a></li></ul></li></ul>
<h3 id="03-26-2013"><b>03-26-2013</b></h3>
<ul><li><a href="/documents/special-fraud-alerts/867/POD.pdf">Physician-Owned Entities</a></li>
<li><a href="/documents/special-fraud-alerts/866/OIG_SFA_Lab.pdf">Same document again</a></li></ul>
<h2 id="special-advisory-bulletins">Bulletins</h2>
<ul><li><a href="https://oig.hhs.gov/documents/special-advisory-bulletins/878/SAB.pdf">Undated bulletin</a></li>
<li><a href="/newsroom/news-releases-articles/x">News Release</a></li></ul>
<h2 id="other-guidance">Other Guidance</h2>
<h3 id="02-08-2012">x</h3>
<ul><li><a href="/compliance/alerts/other-guidance/oig-alerts-physicians-reassignment/">Reassignment alert</a></li>
<li><a href="/compliance/general-compliance-program-guidance/">GCPG landing</a></li></ul>
</main></body></html>
"""


def test_catalog_parsing_dates_collections_and_filters() -> None:
    docs, landings = sources.parse_catalog(CATALOG, "alerts", sources.CATALOG_PAGES["alerts"])
    by_id = {d.doc_id: d for d in docs}
    assert list(by_id) == [
        "special-fraud-alerts-866",
        "special-fraud-alerts-867",
        "special-advisory-bulletins-878",
        "oig-alerts-physicians-reassignment",
    ]
    assert by_id["special-fraud-alerts-866"].published == "2014-06-25"
    assert by_id["special-fraud-alerts-866"].title == "Special Fraud Alert: Lab Payments"
    assert by_id["special-fraud-alerts-867"].published == "2013-03-26"
    # a new <h2> section has no date until its own heading
    assert by_id["special-advisory-bulletins-878"].published is None
    assert by_id["special-advisory-bulletins-878"].collection == "special-advisory-bulletin"
    assert by_id["oig-alerts-physicians-reassignment"].collection == "other-guidance"
    assert landings == ["https://oig.hhs.gov/compliance/general-compliance-program-guidance/"]


def test_landing_page_gives_the_complete_pdf() -> None:
    page = """<main><h1>General Compliance Program Guidance</h1>
    <a href="https://oig.hhs.gov/documents/compliance-guidance/1135/GCPG.pdf">Download Complete Guidance</a>
    <a href="https://oig.hhs.gov/documents/compliance-guidance/1135/GCPG.pdf#page=6">Section</a></main>"""
    refs = sources.parse_landing(page, "https://oig.hhs.gov/compliance/x/", "2023-11-06")
    assert [(r.doc_id, r.title, r.published) for r in refs] == [
        ("compliance-guidance-1135", "General Compliance Program Guidance", "2023-11-06")
    ]


def test_old_html_with_unclosed_paragraphs_keeps_all_text() -> None:
    page = b"<html><body>Date Issued -- April 26, 2000<p>First paragraph of the letter.<p>Second paragraph here.<p>Third.</body></html>"
    text = html_pages(page)[0][1]
    assert "First paragraph" in text and "Second paragraph" in text and "Third." in text
    assert first_date(text) == "2000-04-26"


def test_chunks_overlap_and_keep_pages() -> None:
    para = " ".join(f"Sentence number {i} talks about billing." for i in range(80))
    chunks = chunk_pages(
        [(1, para), (2, "Final short sentence on page two.")], target_words=60, overlap_words=12
    )
    assert len(chunks) > 3
    assert all(c.words <= 60 + 12 for c in chunks)
    assert chunks[0].page == 1
    # consecutive passages share their boundary sentence
    assert chunks[0].text.split(". ")[-1].strip(".") in chunks[1].text
    # the short tail merges into the last passage instead of standing alone
    assert "Final short sentence" in chunks[-1].text
    assert sentences("One. Two three. (Four) five.") == ["One.", "Two three.", "(Four) five."]


def _passage(doc: str, i: int, text: str) -> Passage:
    return Passage(
        f"{doc}#{i}", doc, doc.upper(), f"https://oig.hhs.gov/{doc}.pdf", None, "x", i, text, 0.0
    )


def test_retrieval_caps_passages_per_document() -> None:
    ranked = [_passage("a", i, "t") for i in range(4)] + [
        _passage("b", 0, "t"),
        _passage("c", 0, "t"),
    ]
    out = diversify(ranked, k=4, per_doc=2)
    assert [p.doc_id for p in out] == ["a", "a", "b", "c"]
    assert [p.pid for p in out] == ["P1", "P2", "P3", "P4"]
    assert out[0].link.endswith("#page=0") is False  # page 0 is not a page


def test_memory_index_finds_the_matching_passage() -> None:
    emb = HashingEmbedder()
    passages = [
        _passage("lab", 1, "laboratory payments to referring physicians for specimen collection"),
        _passage("dme", 1, "telemarketing by durable medical equipment suppliers"),
        _passage("hospice", 1, "hospice arrangements with nursing homes"),
    ]
    index = MemoryIndex(passages, emb.embed([p.text for p in passages]))
    assert index.search(emb, "lab pays physicians for specimen collection", k=1)[0].doc_id == "lab"
    vec = to_pgvector(np.array([0.5, -0.25], dtype=np.float32))
    assert vec == "[0.5,-0.25]"


def test_chart_choice_follows_the_result_shape() -> None:
    assert chart_spec(["data_year", "payment"], [[2022, 1.0], [2023, 2.0]]) == {
        "type": "line", "x": "data_year", "y": ["payment"]}  # fmt: skip
    assert chart_spec(["state", "n"], [["TX", 5], ["CA", 4]]) == {
        "type": "bar",
        "x": "state",
        "y": ["n"],
    }
    assert chart_spec(["n"], [[5]]) is None
    # ranks are not plotted (rank 1 = riskiest); another number is
    assert chart_spec(["provider_name", "risk_rank"], [["A", 27], ["B", 35]]) is None
    assert chart_spec(["state", "best_rank", "n"], [["TX", 1, 5], ["CA", 2, 4]]) == {
        "type": "bar", "x": "state", "y": ["n"]}  # fmt: skip
    assert chart_spec(["state", "n"], [["TX", 5]]) is None  # one row: the table is enough
