"""Ratios from the normalised statements (real Vinci filings and small synthetic statements, offline).

Vinci's inputs are the hand-checked 2024 figures of its universal registration document (EUR
millions): revenue 72,459, operating income 8,783, net income 5,274, net income group share
4,863, equity group share 29,947, total equity 34,032, total assets 129,491.
"""

from __future__ import annotations

import math

import pandas as pd
import pytest

from eurofin.company import Financials
from eurofin.filing import Filing
from eurofin.ratios import RATIOS, compute_ratios, format_ratio, get_ratio, ratios_for
from eurofin.statements import _DETAIL_COLUMNS, Statement


@pytest.fixture
def vinci(vinci_filings: list[Filing]) -> pd.DataFrame:
    return Financials("VINCI", vinci_filings).ratios().to_df()


@pytest.mark.parametrize(
    ("ratio", "expected"),
    [
        ("operating_margin", 8_783 / 72_459),
        ("net_margin", 5_274 / 72_459),
        ("return_on_equity", 4_863 / 29_947),
        ("return_on_assets", 5_274 / 129_491),
        ("equity_ratio", 34_032 / 129_491),
        ("asset_turnover", 72_459 / 129_491),
    ],
)
def test_vinci_2024_ratios(vinci: pd.DataFrame, ratio: str, expected: float) -> None:
    assert vinci.loc[ratio, 2024] == pytest.approx(expected)


def test_missing_input_gives_nan_never_a_substitute(vinci: pd.DataFrame) -> None:
    # Vinci tags no IFRS profit before tax, and its capex line mixes PPE and intangibles in
    # an extension concept: these ratios stay empty rather than being estimated.
    assert math.isnan(vinci.loc["effective_tax_rate", 2024])
    assert math.isnan(vinci.loc["free_cash_flow", 2024])


def statement(kind: str, values: dict[str, float], unit: str = "iso4217:EUR") -> Statement:
    table = pd.DataFrame({2024: values}, dtype=float)
    details = pd.DataFrame(
        [{"item": k, "fiscal_year": 2024, "value": v, "unit": unit} for k, v in values.items()],
        columns=_DETAIL_COLUMNS,
    )
    return Statement(kind, "ACME", table, details)  # type: ignore[arg-type]


def acme() -> list[Statement]:
    return [
        statement(
            "income",
            {
                "revenue": 1_000.0,
                "gross_profit": 400.0,
                "operating_income": 150.0,
                "finance_costs": -30.0,  # expenses are negative in normalised statements
                "profit_before_tax": 120.0,
                "income_tax": -30.0,
                "net_income": 90.0,
                "net_income_attributable_to_parent": 80.0,
            },
        ),
        statement(
            "balance",
            {
                "current_assets": 600.0,
                "current_liabilities": 400.0,
                "total_assets": 2_000.0,
                "total_equity": 500.0,
                "equity_attributable_to_parent": 400.0,
                "total_liabilities": 1_500.0,
            },
        ),
        statement(
            "cash_flow",
            {"operating_cash_flow": 200.0, "capex_ppe": -70.0, "capex_intangibles": -10.0},
        ),
    ]


def test_formulas_and_signs() -> None:
    table = compute_ratios("ACME", acme(), "consolidated").to_df()[2024]
    assert table["gross_margin"] == pytest.approx(0.40)
    assert table["effective_tax_rate"] == pytest.approx(0.25)  # tax is negative, the rate positive
    assert table["interest_cover"] == pytest.approx(5.0)
    assert table["current_ratio"] == pytest.approx(1.5)
    assert table["liabilities_to_equity"] == pytest.approx(3.0)
    assert table["return_on_equity"] == pytest.approx(0.20)  # group share
    assert table["free_cash_flow"] == pytest.approx(120.0)  # capex is negative
    assert table["free_cash_flow_margin"] == pytest.approx(0.12)
    assert table["capex_to_revenue"] == pytest.approx(0.08)


def test_zero_denominator_is_nan() -> None:
    statements = acme()
    statements[0] = statement("income", {"revenue": 0.0, "operating_income": 10.0})
    assert math.isnan(
        compute_ratios("ACME", statements, "consolidated").to_df().loc["operating_margin", 2024]
    )


def test_details_and_formulas_explain_every_value() -> None:
    result = compute_ratios("ACME", acme(), "consolidated")
    inputs = result.details[
        (result.details["ratio"] == "net_margin") & (result.details["fiscal_year"] == 2024)
    ]
    assert dict(zip(inputs["input"], inputs["value"], strict=True)) == {
        "net_income": 90.0,
        "revenue": 1_000.0,
    }
    assert result.formulas.set_index("ratio").loc["net_margin", "formula"] == "net_income / revenue"
    assert result.currencies == ["EUR"]


def test_statutory_accounts_use_their_own_definitions() -> None:
    statutory = {r.name for r in ratios_for("statutory")}
    assert "free_cash_flow" not in statutory  # French statutory accounts have no cash flow statement
    assert get_ratio("return_on_equity", "statutory").formula == "net_income / total_equity"
    assert get_ratio("return_on_equity", "consolidated").formula.startswith(
        "net_income_attributable_to_parent"
    )
    with pytest.raises(ValueError, match="not available for statutory"):
        get_ratio("current_ratio", "statutory")
    with pytest.raises(ValueError, match="Unknown ratio"):
        get_ratio("ebitda_margin")


def test_every_ratio_input_is_a_known_line_item() -> None:
    from eurofin.concepts import FR_LINE_ITEMS, LINE_ITEMS

    names = {"consolidated": {i.name for i in LINE_ITEMS}, "statutory": {i.name for i in FR_LINE_ITEMS}}
    for ratio in RATIOS:
        for accounts in ratio.accounts:
            assert set(ratio.inputs) <= names[accounts], (ratio.name, accounts)


def test_format_ratio() -> None:
    assert format_ratio(0.1234, "percent") == "12.3%"
    assert format_ratio(1.5, "times") == "1.50x"
    assert format_ratio(2.5e9, "amount") == "2,500"
    assert format_ratio(math.nan, "percent") == "—"
