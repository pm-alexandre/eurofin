"""Capital expenditure lines, from real reports (trimmed fixtures, offline).

Values were checked by hand against the consolidated cash flow statements of the published ESEF
reports (amounts in brackets, hence negative here):

- Novo Nordisk, Annual Report 2025 (DKK million): purchase of property, plant and equipment
  (60,140) in 2025 and (47,164) in 2024; purchase of intangible assets (29,973) in 2025.
- Philips, Annual Report 2025 (EUR million): capital expenditures on property, plant and
  equipment (269) in 2025; purchase of intangible assets (136).
- Ahold Delhaize, Annual Report 2025 (EUR million): "purchase of non-current assets (gross cash
  CapEx)" (2,564) in 2025, tagged by the company as purchase of property, plant and equipment.
"""

from __future__ import annotations

import math

import pytest

from eurofin.ratios import compute_ratios
from eurofin.sources.xbrl_filings import XbrlFilingsClient
from eurofin.statements import Statement, build_statement

from .conftest import make_filing

M = 1_000_000
NOVO = ("549300DAQ1CVT6CXN342", {"17554": "2024-12-31", "24266": "2025-12-31"})
PHILIPS = ("H1FJE8H61JGM1JSGM897", {"23730": "2025-12-31"})
AHOLD = ("724500C9GNBV20UYRX36", {"23719": "2025-12-28"})


def cash_flow(client: XbrlFilingsClient, company: tuple[str, dict[str, str]]) -> Statement:
    lei, filings = company
    return build_statement("cash_flow", lei, [make_filing(client, lei, i, end) for i, end in filings.items()])


@pytest.mark.parametrize(
    ("company", "item", "year", "expected"),
    [
        (NOVO, "capex_ppe", 2025, -60_140 * M),
        (NOVO, "capex_ppe", 2024, -47_164 * M),
        (NOVO, "capex_intangibles", 2025, -29_973 * M),
        (PHILIPS, "capex_ppe", 2025, -269 * M),
        (PHILIPS, "capex_intangibles", 2025, -136 * M),
        (AHOLD, "capex_ppe", 2025, -2_564 * M),
    ],
)
def test_capital_expenditure(
    client: XbrlFilingsClient, company: tuple[str, dict[str, str]], item: str, year: int, expected: float
) -> None:
    assert cash_flow(client, company).to_df().loc[item, year] == pytest.approx(expected)


def test_capex_keeps_its_ifrs_concept(client: XbrlFilingsClient) -> None:
    details = cash_flow(client, NOVO).details
    row = details[(details["item"] == "capex_ppe") & (details["fiscal_year"] == 2025)].iloc[0]
    assert row["concept"] == "ifrs-full:PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities"
    assert row["xbrl_value"] == 60_140 * M and row["sign"] == -1


def free_cash_flow(client: XbrlFilingsClient, company: tuple[str, dict[str, str]], year: int) -> float:
    lei, filings = company
    reports = [make_filing(client, lei, i, end) for i, end in filings.items()]
    statements = [build_statement(kind, lei, reports) for kind in ("income", "balance", "cash_flow")]
    return float(compute_ratios(lei, statements, "consolidated").to_df().loc["free_cash_flow", year])


def test_free_cash_flow_needs_every_input(client: XbrlFilingsClient) -> None:
    # Novo Nordisk 2025: operating cash flow 119,102 - 60,140 - 29,973
    assert free_cash_flow(client, NOVO, 2025) == pytest.approx(28_989 * M)
    # Ahold tags no separate purchase of intangible assets: the ratio stays empty, never estimated.
    assert math.isnan(free_cash_flow(client, AHOLD, 2025))
