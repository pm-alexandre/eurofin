"""Readable display of statements, ratios and financials: text repr and Jupyter HTML."""

from __future__ import annotations

from datetime import date

import pandas as pd

from eurofin._display import format_amount, pick_scale
from eurofin.company import Financials
from eurofin.filing import Filing
from eurofin.statements import _DETAIL_COLUMNS, Statement


def small_statement(company: str = "ACME") -> Statement:
    """A small company's income statement: amounts in the hundreds of thousands."""
    values = {"revenue": 452_000.0, "employee_expenses": -301_500.0, "operating_income": 20_250.0}
    table = pd.DataFrame({2024: values, 2025: {**values, "operating_income": float("nan")}}, dtype=float)
    details = pd.DataFrame(
        [
            {
                "item": "revenue",
                "fiscal_year": 2024,
                "value": 452_000.0,
                "concept": "fi_MC:x673",
                "xbrl_value": 452_000.0,
                "sign": 1,
                "unit": "iso4217:EUR",
                "decimals": 2,
                "period_start": date(2024, 1, 1),
                "period_end": date(2024, 12, 31),
                "filing_id": "f1",
            },
            {
                "item": "employee_expenses",
                "fiscal_year": 2024,
                "value": -301_500.0,
                "concept": "fi_MC:x5",
                "xbrl_value": 301_500.0,
                "sign": -1,
                "unit": "iso4217:EUR",
                "decimals": 2,
                "period_start": date(2024, 1, 1),
                "period_end": date(2024, 12, 31),
                "filing_id": "f1",
            },
        ],
        columns=_DETAIL_COLUMNS,
    )
    return Statement("income", company, table, details)


def test_scale_and_amounts() -> None:
    assert pick_scale(pd.DataFrame({2024: [5e9]}, index=["revenue"]), set()) == (1e6, "millions")
    assert pick_scale(pd.DataFrame({2024: [452_000.0]}, index=["revenue"]), set()) == (1e3, "thousands")
    assert pick_scale(pd.DataFrame({2024: [9_000.0]}, index=["revenue"]), set()) == (1.0, "")
    assert format_amount(-0.4, 1e3) == "0"  # never "-0"
    assert format_amount(float("nan"), 1e3) == "NaN"


def test_repr_scales_small_companies() -> None:
    text = repr(small_statement())
    assert "(EUR thousands)" in text and "452" in text and "-302" in text


def test_html_marks_labels_negatives_totals_and_provenance() -> None:
    html = small_statement()._repr_html_()
    assert "Income statement (EUR thousands)" in html
    assert "Personnel expenses" in html  # the Finnish label (fi_MC concepts), not only the item name
    assert 'class="num neg"' in html  # expenses stand out
    assert 'class="total"' in html  # operating income in bold
    assert 'class="num missing"' in html  # NaN, never filled in
    assert "fi_MC:x5 · 2024-01-01 to 2024-12-31 · iso4217:EUR · decimals 2" in html
    assert "reported 301,500.0 (sign flipped)" in html


def test_html_escapes_company_names() -> None:
    html = small_statement("A&B <Holding>")._repr_html_()
    assert "A&amp;B &lt;Holding&gt;" in html and "<Holding>" not in html


def test_empty_statement_says_so() -> None:
    empty = Statement("cash_flow", "ACME", pd.DataFrame(dtype=float), pd.DataFrame(columns=_DETAIL_COLUMNS))
    html = empty._repr_html_()
    assert "No line item reported" in html and "(?)" not in html


def test_ratios_and_financials_html(vinci_filings: list[Filing]) -> None:
    fin = Financials("VINCI", vinci_filings)
    ratios = fin.ratios()._repr_html_()
    assert "VINCI</b> — Ratios" in ratios and "operating_income / revenue" in ratios and "12.1%" in ratios
    assert repr(fin).startswith("<Financials VINCI, 20") and "consolidated accounts" in repr(fin)
    html = fin._repr_html_()
    assert "Accounts: consolidated accounts." in html
    assert html.count("eurofin-table") >= 3  # the three statements
    assert "72,459" in html
