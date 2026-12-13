"""French mappings against real INPI filings, every value checked by hand against the filed PDF.

- ``michelin_2024_complete.json``: Compagnie Générale des Établissements Michelin (SIREN 855200887),
  complete accounts at 31 December 2024, compared with the "Comptes annuels" pages of the
  filed document (balance sheet p. 443, income statement p. 444 of the 2024 URD), in k€.
- ``michelin_2024_consolidated.json``: the Michelin group's consolidated accounts at 31 December
  2024 (INPI type "K"), compared with the consolidated statements of the 2024 URD (income
  statement, balance sheet) and Michelin's ESEF report for the same year, in € millions.
- ``sample_2024_simplified.json``: a small company's simplified accounts (cerfa 2033-A/B) at
  31 December 2024, identifiers removed; compared with the filed cerfa forms, in €.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from eurofin.checks import check_statements
from eurofin.french import build_french_statement
from eurofin.sources.inpi import InpiAccounts

FIXTURES = Path(__file__).parent / "fixtures" / "inpi"


def accounts(name: str) -> InpiAccounts:
    return InpiAccounts.from_api(json.loads((FIXTURES / name).read_text(encoding="utf-8")))


MICHELIN_2024 = {  # thousands of euros, as published
    "revenue": 1_797_318,
    "operating_revenue": 1_970_851,
    "employee_expenses": -2_712,  # "Salaires, traitements et charges sociales" on one line (FY)
    "operating_income": 160_375,
    "finance_income": 1_175_501,
    "finance_costs": -142_154,
    "financial_result": 1_033_347,
    "exceptional_result": -410,
    "income_tax": 23_562,  # a tax income for the head of the French tax group
    "net_income": 1_216_874,
    "non_current_assets": 12_483_941,
    "current_assets": 4_165_618,
    "cash": 2_914_626,
    "total_assets": 16_685_508,
    "share_capital": 352_874,
    "total_equity": 7_057_308,
    "total_debts": 9_628_200,
    "total_equity_and_liabilities": 16_685_508,
}

MICHELIN_GROUP_2024 = {  # millions of euros, as published in the consolidated statements
    "revenue": 27_193,
    "operating_income": 2_631,
    "net_income": 1_890,
    "net_income_attributable_to_parent": 1_884,
    "net_income_attributable_to_nci": 6,
    "goodwill": 2_829,
    "non_current_assets": 22_013,
    "current_assets": 15_339,
    "total_assets": 37_352,
    "total_equity_and_liabilities": 37_352,
}

SIMPLIFIED_2024 = {  # euros
    "revenue": 83_215,  # services (218)
    "operating_revenue": 83_438,
    "employee_expenses": -31_820,  # 22,545 wages + 9,275 social charges
    "operating_income": 19_372,
    "finance_costs": -2_300,
    "exceptional_result": 71_414,  # 151,667 exceptional income - 80,253 exceptional charges
    "income_tax": -4_473,
    "net_income": 84_012,
    "non_current_assets": 30_847,
    "current_assets": 174_526,
    "cash": 168_729,
    "total_assets": 205_372,
    "share_capital": 5_000,
    "total_equity": 152_759,
    "total_debts": 52_614,
    "total_equity_and_liabilities": 205_372,
}


@pytest.mark.parametrize(
    ("fixture", "expected", "scale"),
    [
        ("michelin_2024_complete.json", MICHELIN_2024, 1000),
        ("sample_2024_simplified.json", SIMPLIFIED_2024, 1),
        ("michelin_2024_consolidated.json", MICHELIN_GROUP_2024, 1_000_000),
    ],
)
def test_values_match_the_filed_accounts(fixture: str, expected: dict[str, int], scale: int) -> None:
    acc = accounts(fixture)
    assert acc.fiscal_year == 2024 and acc.currency == "EUR"
    income = build_french_statement("income", "X", [acc]).to_df()[2024]
    balance = build_french_statement("balance", "X", [acc]).to_df()[2024]
    found = {**income.to_dict(), **balance.to_dict()}
    for item, value in expected.items():
        assert found[item] == pytest.approx(value * scale, abs=scale / 2), item


def test_items_not_filled_in_are_missing_not_zero() -> None:
    simplified = build_french_statement("income", "X", [accounts("sample_2024_simplified.json")])
    assert "finance_income" not in simplified.to_df().index  # line 280 left blank
    michelin = build_french_statement("balance", "X", [accounts("michelin_2024_complete.json")])
    assert "provisions" not in michelin.to_df().index  # no provisions line in the published balance sheet


def test_published_accounts_pass_the_consistency_checks() -> None:
    for fixture in (
        "michelin_2024_complete.json",
        "sample_2024_simplified.json",
        "michelin_2024_consolidated.json",
    ):
        acc = accounts(fixture)
        statements = [build_french_statement(k, "X", [acc]) for k in ("income", "balance", "cash_flow")]
        assert check_statements(statements) == [], fixture


def test_provenance_of_signed_sums() -> None:
    details = build_french_statement("income", "X", [accounts("sample_2024_simplified.json")]).details
    row = details.set_index("item").loc["exceptional_result"]
    assert row["concept"] == "cerfa:290-cerfa:300"
    assert str(row["period_start"]) == "2024-01-01"


def test_consolidated_leaves_out_ambiguous_lines() -> None:
    acc = accounts("michelin_2024_consolidated.json")
    assert acc.kind == "K"
    balance = build_french_statement("balance", "X", [acc]).to_df()
    income = build_french_statement("income", "X", [acc]).to_df()
    # DL (18,634) and HK (-555) are keyed in, but their meaning varies between groups.
    assert acc.amount(2, "DL", "m1") == 18_634_000_000 and acc.amount(4, "HK", "m1") == -555_000_000
    assert "total_equity" not in balance.index and "income_tax" not in income.index
    statements = [balance, income]
    assert all(not s.empty for s in statements)
