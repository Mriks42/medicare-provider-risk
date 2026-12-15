from __future__ import annotations

import json

from mpr_pipeline.sources.cms import parse_catalog
from mpr_pipeline.sources.leie import parse_leie_page


def test_cms_catalog_picks_by_provider_only_one_per_year(fixtures):
    catalog = json.loads((fixtures / "cms_catalog_sample.json").read_text())
    releases = parse_catalog(catalog)
    assert [r.year for r in releases] == [2022, 2023]

    r2022, r2023 = releases
    # two 2022 entries: the most recently modified wins
    assert r2022.modified == "2025-03-26"
    assert r2022.csv_url.endswith("/bbb/D22_Prov.csv")
    assert r2022.api_dataset_id == "21555c17-ec1b-4e74-b2c6-925c6cbb3147"

    assert r2023.label == "2023-12-31"
    assert r2023.modified == "2025-09-09"
    assert r2023.csv_url.endswith("/D23_Prov.csv")  # not the "Provider and Service" file
    assert r2023.api_dataset_id == "8ba584c6-a43a-4b0b-a35a-eb9a59e3a571"
    assert r2023.dictionary_url and r2023.dictionary_url.endswith("data-dictionary")


def test_leie_page_parsing(fixtures):
    page = parse_leie_page((fixtures / "leie_page_sample.html").read_text())
    assert page.updated_url == "https://oig.hhs.gov/exclusions/downloadables/UPDATED.csv"
    assert page.updated_label == "11-2026"
    assert page.covers_through == "2026-11-30"
    assert page.layout_url == "https://oig.hhs.gov/exclusions/files/leie_record_layout.pdf"
    assert [(s.month, s.kind) for s in page.supplements] == [
        ("2025-01", "excl"),
        ("2025-01", "rein"),
        ("2026-11", "excl"),
        ("2026-11", "rein"),
    ]
    assert page.supplements[-1].url.endswith("/2026/2611rein.csv")
