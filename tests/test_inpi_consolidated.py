"""French consolidated accounts (INPI type "K"), offline (simulated API responses).

The layout follows INPI's API documentation ("Postes associés aux comptes consolidés", v4).
The mapping is checked against a real filing in ``test_inpi_real.py``.
"""

from __future__ import annotations

import math
from pathlib import Path

import pytest

from eurofin import FrenchCompany
from eurofin.company import load_financials

from .test_inpi import COMPLETE_2023, SIREN, FakeInpi, entry, make_client

GROUP_2023 = {
    1: {"A2": {"m3": 300, "m4": 280}, "BJ": {"m3": 2_000, "m4": 1_900}, "CF": {"m3": 250, "m4": 200},
        "CJ": {"m3": 1_500, "m4": 1_400}, "CO": {"m3": 3_500, "m4": 3_300}},
    2: {"DA": {"m1": 100, "m2": 100}, "DL": {"m1": 1_400, "m2": 1_300}, "P7": {"m1": 100, "m2": 90},
        "DR": {"m1": 200, "m2": 180}, "EC": {"m1": 1_800, "m2": 1_730}, "EE": {"m1": 3_500, "m2": 3_300}},
    3: {"FJ": {"m3": 5_000, "m4": 4_600}, "FR": {"m3": 5_100, "m4": 4_700}, "GG": {"m3": 400, "m4": 350},
        "GP": {"m3": 10, "m4": 8}, "GU": {"m3": 40, "m4": 35}, "GV": {"m3": -30, "m4": -27}},
    4: {"HK": {"m1": -90, "m2": -80}, "R6": {"m1": 250, "m2": 220}, "R7": {"m1": 20, "m2": 15},
        "R8": {"m1": 230, "m2": 205}},
}  # fmt: skip

# The next year's accounts give 2023 restated (total assets 3,600 instead of 3,500).
GROUP_2024 = {
    1: {"CO": {"m3": 3_800, "m4": 3_600}},
    2: {"EE": {"m1": 3_800, "m2": 3_600}},
    3: {"FJ": {"m3": 5_400, "m4": 5_000}},
    4: {"R6": {"m1": 260, "m2": 250}, "R8": {"m1": 240, "m2": 230}},
}  # fmt: skip


@pytest.fixture
def group(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> FakeInpi:
    fake = FakeInpi(
        [
            entry("c23", "2023-12-31", "C", COMPLETE_2023),
            entry("k23", "2023-12-31", "K", GROUP_2023),
            entry("k24", "2024-12-31", "K", GROUP_2024, filed="2025-05-01"),
        ]
    )
    monkeypatch.setattr("eurofin.french.InpiClient", lambda: make_client(tmp_path, fake))
    return fake


def test_statutory_by_default_consolidated_on_request(group: FakeInpi) -> None:
    acme = FrenchCompany(SIREN)
    assert [a.kind for a in acme.annual_accounts()] == ["C"]
    assert [(a.fiscal_year, a.kind) for a in acme.annual_accounts(consolidated=True)] == [
        (2024, "K"),
        (2023, "K"),
    ]
    fin = acme.financials(consolidated=True)
    assert fin.accounts == "consolidated" and "consolidated group accounts" in (fin.basis or "")


def test_consolidated_items_follow_the_documented_layout(group: FakeInpi) -> None:
    fin = FrenchCompany(SIREN).financials(start=2023, end=2023, consolidated=True)
    income = fin.income_statement().to_df()[2023]
    assert income["revenue"] == 5_000 and income["operating_income"] == 400
    assert income["finance_costs"] == -40 and income["financial_result"] == -30
    assert income["net_income"] == 250
    assert income["net_income_attributable_to_parent"] == 230
    assert income["net_income_attributable_to_nci"] == 20
    assert "income_tax" not in income  # keyed in with either sign: not mapped
    balance = fin.balance_sheet().to_df()[2023]
    assert balance["goodwill"] == 300 and balance["total_assets"] == 3_500
    assert balance["total_equity_and_liabilities"] == 3_500 and balance["cash"] == 250
    # DL holds the group share or the total equity, depending on who keyed it in: not mapped.
    assert "equity_attributable_to_parent" not in balance and "total_equity" not in balance
    details = fin.income_statement().details.set_index("item")
    assert details.loc["net_income", "concept"] == "cerfa:R6"


def test_unkeyed_line_is_nan_not_nil(group: FakeInpi) -> None:
    income = (
        FrenchCompany(SIREN).financials(start=2024, consolidated=True).income_statement(include_empty=True)
    )
    assert math.isnan(income.to_df().loc["net_income_attributable_to_nci", 2024])


def test_restated_prior_year_is_flagged(group: FakeInpi) -> None:
    issues = [str(i) for i in FrenchCompany(SIREN).financials(start=2023, consolidated=True).check()]
    assert any(
        "total assets: 3,500 in the 2023 accounts, 3,600 as prior-year figure in the 2024" in i
        for i in issues
    )
    assert not any("revenue" in i for i in issues)  # 5,000 both times


def test_figures_repeated_from_the_year_before_are_flagged(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    again = {**GROUP_2024, 3: {"FJ": {"m3": 5_000, "m4": 4_600}}}  # 2023 revenue keyed in again
    fake = FakeInpi([entry("k23", "2023-12-31", "K", GROUP_2023), entry("k24", "2024-12-31", "K", again)])
    monkeypatch.setattr("eurofin.french.InpiClient", lambda: make_client(tmp_path, fake))
    issues = [str(i) for i in FrenchCompany(SIREN).financials(consolidated=True).check()]
    assert any(i.startswith("2024: revenue: 5,000, exactly as in the 2023 accounts") for i in issues), issues


def test_no_consolidated_accounts_explains(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from eurofin import NoFilingsFound

    fake = FakeInpi([entry("c23", "2023-12-31", "C", COMPLETE_2023)])
    monkeypatch.setattr("eurofin.french.InpiClient", lambda: make_client(tmp_path, fake))
    with pytest.raises(NoFilingsFound, match="Only the parent company of a group files them"):
        FrenchCompany(SIREN).financials(consolidated=True)


def test_registries_without_group_accounts_refuse_consolidated() -> None:
    from eurofin import FinnishCompany

    with pytest.raises(ValueError, match="consolidated accounts are available for listed companies"):
        load_financials(FinnishCompany("0681365-1"), consolidated=True)


def test_cli_and_mcp_take_the_option(group: FakeInpi) -> None:
    from typer.testing import CliRunner

    from eurofin.cli import app

    from .test_mcp_server import call

    result = CliRunner().invoke(app, ["show", SIREN, "--consolidated", "-s", "all"], env={"COLUMNS": "200"})
    assert result.exit_code == 0, result.output
    assert "net_income_attributable_to_parent" in result.output
    assert "INPI keys in no cash flow statement of consolidated accounts" in result.output
    error, payload = call("get_statement", {"company": SIREN, "statement": "income", "consolidated": True})
    assert not error, payload
    items = {i["item"]: i for i in payload["items"]}
    assert items["net_income"]["values"]["2024"] == 260
    assert items["net_income"]["xbrl_concepts"] == ["cerfa:R6"]
