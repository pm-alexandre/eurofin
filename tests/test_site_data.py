"""The home page's figures and countries (docs/assets/home/data.js) match what eurofin returns."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from eurofin.countries import COUNTRIES
from eurofin.filing import Filing
from eurofin.statements import build_statement

from .conftest import VINCI_LEI

DATA = Path(__file__).parent.parent / "docs" / "assets" / "home" / "data.js"


@pytest.fixture(scope="module")
def site() -> dict[str, Any]:
    text = DATA.read_text(encoding="utf-8")
    data: dict[str, Any] = json.loads(text.split("window.EUROFIN = ", 1)[1].rstrip().rstrip(";"))
    return data


def test_countries_are_up_to_date(site: dict[str, Any]) -> None:
    shown = {(c["code"], c["listed"], c["registry"], c["example"]) for c in site["countries"]}
    assert shown == {(c.code, c.listed, c.registry, c.example) for c in COUNTRIES}


def test_map_draws_every_country() -> None:
    text = (DATA.parent / "map.js").read_text(encoding="utf-8")
    drawn = json.loads(text.split("window.EUROFIN_MAP = ", 1)[1].rstrip().rstrip(";"))["countries"]
    assert drawn.keys() == {c.code for c in COUNTRIES}
    assert all(country["path"] for country in drawn.values())


def test_every_figure_can_be_converted(site: dict[str, Any]) -> None:
    for company in site["companies"].values():
        for statement in company["statements"].values():
            for cell in (cell for row in statement["rows"] for cell in row["cells"] if cell):
                start, end = cell["period_start"], cell["period_end"]
                rates = site["rates"][f"{start}/{end}" if start else end]
                assert rates.keys() == {"USD", "GBP", "CHF", "SEK"}
                assert all(rate > 0 for rate in rates.values())


def test_vinci_figures_are_those_of_the_reports(site: dict[str, Any], vinci_filings: list[Filing]) -> None:
    income = site["companies"]["vinci"]["statements"]["income"]
    expected = build_statement("income", VINCI_LEI, vinci_filings).to_df()
    for row in income["rows"]:
        for year, cell in zip(income["years"], row["cells"], strict=True):
            if cell is not None:
                assert cell["value"] == pytest.approx(expected.loc[row["item"], year])
