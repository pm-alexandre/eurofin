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


def test_vinci_figures_are_those_of_the_reports(site: dict[str, Any], vinci_filings: list[Filing]) -> None:
    income = site["companies"]["vinci"]["statements"]["income"]
    expected = build_statement("income", VINCI_LEI, vinci_filings).to_df()
    for row in income["rows"]:
        for year, cell in zip(income["years"], row["cells"], strict=True):
            if cell is not None:
                assert cell["value"] == pytest.approx(expected.loc[row["item"], year])
