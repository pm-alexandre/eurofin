"""Full statements of Vinci, from its real ESEF filings (trimmed fixtures, offline).

Expected values were checked by hand against Vinci's 2024 universal registration document
(ESEF version, notes to the consolidated financial statements): operating expenses (63,770),
operating income from ordinary activities 8,997, share-based payments (462), recurring operating
income 8,850, operating income 8,783, cost of net financial debt (1,191), other financial income
and expense (217), income tax (2,102), net income attributable to owners of the parent 4,863,
earnings per share 8.53 (basic) and 8.43 (diluted), all in EUR millions except per share data.
Brackets in the report are the "negated" presentation signs reproduced here.
"""

from __future__ import annotations

import pandas as pd
import pytest

from eurofin.company import Financials
from eurofin.filing import Filing
from eurofin.full_statements import build_full_statement
from eurofin.statements import Statement

M = 1_000_000


@pytest.fixture
def income(vinci_filings: list[Filing]) -> Statement:
    return build_full_statement("income", "VINCI", vinci_filings)


def line(stmt: Statement, label: str, year: int) -> float:
    return float(stmt.to_df().loc[label, year])


@pytest.mark.parametrize(
    ("label", "expected"),
    [
        ("Revenue from contracts with customers", 72_459 * M),
        ("Operating expense", -63_770 * M),  # negated label: shown as a deduction, like the report
        ("Profit loss from ordinary operating activities", 8_997 * M),
        ("Expense from share-based payment transactions with employees", -462 * M),
        ("Profit loss from operating activities recurring", 8_850 * M),
        ("Profit (loss) from operating activities", 8_783 * M),
        ("Net finance costs", -1_191 * M),
        ("Other finance income (cost)", -217 * M),
        ("Tax expense (income)", -2_102 * M),
        ("Profit (loss), attributable to owners of parent", 4_863 * M),
        ("Basic earnings (loss) per share", 8.53),
        ("Diluted earnings (loss) per share", 8.43),
    ],
)
def test_income_statement_lines_match_the_published_report(
    income: Statement, label: str, expected: float
) -> None:
    assert line(income, label, 2024) == pytest.approx(expected)


def test_lines_follow_the_company_presentation(income: Statement) -> None:
    labels = income.to_df().index.tolist()
    assert labels[0] == "Profit or loss:"  # a heading
    order = [
        "Revenue from contracts with customers",
        "Operating expense",
        "Profit (loss) from operating activities",
        "Tax expense (income)",
        "Profit (loss)",
        "Basic earnings (loss) per share",
    ]
    assert [labels.index(x) for x in order] == sorted(labels.index(x) for x in order)
    # Vinci's own split of revenue, an extension concept, is shown where Vinci shows it.
    assert any(x.startswith("Revenue from contracts with customers other than") for x in labels)


def test_outline_and_details_keep_the_raw_xbrl_facts(income: Statement) -> None:
    assert income.outline is not None
    outline = income.outline.set_index("item")
    assert outline.loc["Profit or loss:", "abstract"]
    assert outline.loc["Profit or loss:", "depth"] == 0
    assert outline.loc["Operating expense", "depth"] > outline.loc["Profit (loss)", "depth"]
    assert outline.loc["Operating expense", "concept"] == "ifrs-full:OperatingExpense"
    detail = income.details.set_index(["item", "fiscal_year"]).loc[("Operating expense", 2024)]
    assert detail["xbrl_value"] == 63_770 * M  # reported positive in XBRL
    assert detail["sign"] == -1
    assert detail["unit"] == "iso4217:EUR"
    assert detail["concept"] == "ifrs-full:OperatingExpense"


def test_headings_have_no_values_and_are_kept_only_above_lines(income: Statement) -> None:
    assert income.outline is not None
    headings = income.outline.loc[income.outline["abstract"], "item"]
    assert income.to_df().loc[headings].isna().all().all()


def test_balance_sheet_spans_assets_and_liabilities(vinci_filings: list[Filing]) -> None:
    balance = build_full_statement("balance", "VINCI", vinci_filings)
    assert line(balance, "Total assets", 2024) == line(balance, "Total equity and liabilities", 2024)
    assert line(balance, "Total assets", 2024) == 129_491 * M
    assert line(balance, "Treasury shares", 2024) == -1_566 * M


def test_cash_flow_ends_with_closing_net_cash(vinci_filings: list[Filing]) -> None:
    cash = build_full_statement("cash_flow", "VINCI", vinci_filings)
    labels = cash.to_df().index.tolist()
    assert labels[-1].startswith("Cash and cash equivalents if different")
    assert line(cash, labels[-1], 2024) == 14_297 * M  # "Trésorerie nette" at 31 Dec 2024


def test_every_year_uses_its_own_filing(vinci_filings: list[Filing], income: Statement) -> None:
    assert income.to_df().columns.tolist() == [2023, 2024, 2025]
    ids = income.details.groupby("fiscal_year")["filing_id"].unique()
    assert {year: list(v) for year, v in ids.items()} == {2023: ["12530"], 2024: ["17110"], 2025: ["23793"]}


def test_millions_keep_per_share_lines(income: Statement) -> None:
    table = income.to_df(millions=True)
    assert table.loc["Revenue from contracts with customers", 2024] == pytest.approx(72_459)
    assert table.loc["Basic earnings (loss) per share", 2024] == pytest.approx(8.53)


def test_financials_full_switch(vinci_filings: list[Filing]) -> None:
    fin = Financials("VINCI", vinci_filings)
    assert fin.income_statement().outline is None
    full = fin.income_statement(full=True)
    assert full.outline is not None
    assert isinstance(full.to_df(), pd.DataFrame)


def test_full_statements_need_an_esef_report() -> None:
    from eurofin.exceptions import EurofinError
    from eurofin.statements import build_statement

    fin = Financials("ACME", [], builder=build_statement)  # how French accounts are built
    with pytest.raises(EurofinError, match="listed companies"):
        fin.income_statement(full=True)
