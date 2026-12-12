"""Statements built from real Vinci ESEF filings (trimmed fixtures, offline).

Expected values come from Vinci's ESEF annual reports (the legally published version of the
annual financial report). Headline figures were also cross-checked against Vinci's published
results: FY2024 revenue (IFRS 15) 72,459 MEUR, net income group share 4,863 MEUR, basic EPS 8.53 EUR.
Accounting identities below guard the mapping of every balance-sheet and income line.
"""

from __future__ import annotations

import json
import math
from pathlib import Path

import pandas as pd
import pytest

from eurofin.filing import Filing
from eurofin.statements import build_statement

M = 1_000_000


@pytest.fixture
def income(vinci_filings: list[Filing]) -> pd.DataFrame:
    return build_statement("income", "VINCI", vinci_filings).to_df()


@pytest.fixture
def balance(vinci_filings: list[Filing]) -> pd.DataFrame:
    return build_statement("balance", "VINCI", vinci_filings).to_df()


@pytest.fixture
def cash_flow(vinci_filings: list[Filing]) -> pd.DataFrame:
    return build_statement("cash_flow", "VINCI", vinci_filings).to_df()


def test_columns_are_fiscal_years_ascending(income: pd.DataFrame) -> None:
    assert income.columns.tolist() == [2023, 2024, 2025]


@pytest.mark.parametrize(
    ("item", "year", "expected"),
    [
        ("revenue", 2023, 69_619 * M),
        ("revenue", 2024, 72_459 * M),
        ("revenue", 2025, 75_372 * M),
        ("operating_income", 2024, 8_783 * M),
        ("income_tax", 2024, -2_102 * M),  # reported positive in XBRL, shown negative
        ("net_income", 2024, 5_274 * M),
        ("net_income_attributable_to_parent", 2023, 4_702 * M),
        ("net_income_attributable_to_parent", 2024, 4_863 * M),
        ("net_income_attributable_to_parent", 2025, 4_903 * M),
        ("net_income_attributable_to_nci", 2024, 410 * M),
        ("eps_basic", 2024, 8.53),
        ("eps_diluted", 2024, 8.43),
    ],
)
def test_income_statement_values(income: pd.DataFrame, item: str, year: int, expected: float) -> None:
    assert income.loc[item, year] == pytest.approx(expected)


@pytest.mark.parametrize(
    ("item", "year", "expected"),
    [
        ("total_assets", 2024, 129_491 * M),
        ("total_assets", 2023, 118_558 * M),
        ("total_equity", 2024, 34_032 * M),
        ("equity_attributable_to_parent", 2024, 29_947 * M),
        ("goodwill", 2024, 19_519 * M),
        ("cash_and_equivalents", 2024, 15_199 * M),
        ("non_current_liabilities", 2024, 40_424 * M),
    ],
)
def test_balance_sheet_values(balance: pd.DataFrame, item: str, year: int, expected: float) -> None:
    assert balance.loc[item, year] == pytest.approx(expected)


@pytest.mark.parametrize(
    ("item", "year", "expected"),
    [
        ("operating_cash_flow", 2024, 11_714 * M),
        ("investing_cash_flow", 2024, -9_051 * M),
        ("financing_cash_flow", 2024, -3_027 * M),
        ("dividends_paid", 2024, -3_472 * M),
        ("lease_payments", 2024, -745 * M),
        ("net_change_in_cash", 2024, -404 * M),
    ],
)
def test_cash_flow_values(cash_flow: pd.DataFrame, item: str, year: int, expected: float) -> None:
    assert cash_flow.loc[item, year] == pytest.approx(expected)


@pytest.mark.parametrize("year", [2023, 2024, 2025])
def test_accounting_identities(income: pd.DataFrame, balance: pd.DataFrame, year: int) -> None:
    rounding = 2 * M  # each figure is rounded to the million in the report
    b, i = balance[year], income[year]
    assert b["total_assets"] == pytest.approx(b["total_equity_and_liabilities"], abs=rounding)
    assert b["total_equity"] == pytest.approx(
        b["equity_attributable_to_parent"] + b["non_controlling_interests"], abs=rounding
    )
    assert i["net_income"] == pytest.approx(
        i["net_income_attributable_to_parent"] + i["net_income_attributable_to_nci"], abs=rounding
    )


def test_missing_concepts_are_nan_not_derived(vinci_filings: list[Filing]) -> None:
    # Vinci does not tag current assets with the IFRS concept: no value is invented.
    full = build_statement("balance", "VINCI", vinci_filings, include_empty=True).to_df()
    assert all(math.isnan(v) for v in full.loc["current_assets"])
    default = build_statement("balance", "VINCI", vinci_filings).to_df()
    assert "current_assets" not in default.index


def test_extension_concepts_are_never_used(vinci_filings: list[Filing]) -> None:
    stmt = build_statement("income", "VINCI", vinci_filings)
    assert stmt.details["concept"].str.startswith("ifrs-full:").all()
    revenue = stmt.details[stmt.details["item"] == "revenue"]
    assert set(revenue["concept"]) == {"ifrs-full:RevenueFromContractsWithCustomers"}


def test_details_keep_provenance(vinci_filings: list[Filing]) -> None:
    stmt = build_statement("income", "VINCI", vinci_filings)
    row = stmt.details.set_index(["item", "fiscal_year"]).loc[("income_tax", 2024)]
    assert row["xbrl_value"] == 2_102 * M
    assert row["sign"] == -1
    assert row["unit"] == "iso4217:EUR"
    assert row["decimals"] == -6
    assert row["filing_id"] == "17110"
    assert stmt.currencies == ["EUR"]


def test_repr_is_readable(vinci_filings: list[Filing]) -> None:
    text = repr(build_statement("income", "VINCI", vinci_filings))
    assert "EUR millions" in text
    assert "72,459" in text and "8.53" in text


def test_exports(vinci_filings: list[Filing], tmp_path: Path) -> None:
    stmt = build_statement("income", "VINCI", vinci_filings)

    stmt.to_csv(tmp_path / "s.csv")
    csv = pd.read_csv(tmp_path / "s.csv", index_col="item")
    assert csv.loc["revenue", "2024"] == 72_459 * M

    stmt.to_excel(tmp_path / "s.xlsx")
    sheets = pd.read_excel(tmp_path / "s.xlsx", sheet_name=None, index_col=0)
    assert set(sheets) == {"statement", "details"}
    assert sheets["statement"].loc["revenue", 2024] == 72_459 * M

    payload = json.loads(stmt.to_json(tmp_path / "s.json"))
    assert payload["items"]["revenue"]["2024"] == 72_459 * M
    assert payload["currencies"] == ["EUR"]
    assert (tmp_path / "s.json").exists()


def test_exports_in_millions_keep_per_share_values(vinci_filings: list[Filing]) -> None:
    income = build_statement("income", "VINCI", vinci_filings)
    table = income.to_df(millions=True)
    assert table.loc["revenue", 2025] == 75_372
    assert table.loc["eps_basic", 2025] == pytest.approx(8.76)
    assert income.to_df().loc["revenue", 2025] == 75_372_000_000  # default stays in full units


def test_csv_for_comma_decimal_spreadsheets(vinci_filings: list[Filing]) -> None:
    text = build_statement("income", "VINCI", vinci_filings).to_csv(decimal=",")
    assert text is not None
    assert text.splitlines()[0] == "item;2023;2024;2025"
    assert "revenue;69619000000;72459000000;75372000000" in text  # no ".0" on whole numbers
    assert "eps_basic;8,28;8,53;8,76" in text


def test_csv_rejects_ambiguous_separators(vinci_filings: list[Filing]) -> None:
    income = build_statement("income", "VINCI", vinci_filings)
    with pytest.raises(ValueError, match="must differ"):
        income.to_csv(decimal=",", sep=",")
