"""Net financial result of listed groups (ifrs-full:FinanceIncomeCost), from real reports.

Values were checked by hand against the consolidated income statements of the published ESEF
reports, where the net figure is shown in brackets when it is a cost:

- Ahold Delhaize, Annual Report 2025 (EUR million): "Net financial expenses" (647) in 2025 and
  (562) in 2024.
- LVMH, 2024 financial documents (EUR million): "Résultat financier" (792) in 2024, (935) in 2023.
- Also checked, not in the fixtures: Airbus 2025 "Total financial result" 268 (a net income,
  positive in XBRL) and AB InBev 2025 "Net finance income/(expense)" (4,465), USD million.
"""

from __future__ import annotations

import math

import pytest

from eurofin.concepts import metric_info
from eurofin.filing import Filing
from eurofin.sources.xbrl_filings import XbrlFilingsClient
from eurofin.statements import Statement, build_statement

from .conftest import make_filing

M = 1_000_000
AHOLD = ("724500C9GNBV20UYRX36", {"23719": "2025-12-28", "17058": "2024-12-29"})
LVMH = ("IOG4E947OATN0KJYSD45", {"17700": "2024-12-31", "13156": "2023-12-31"})


def income(client: XbrlFilingsClient, company: tuple[str, dict[str, str]]) -> Statement:
    lei, filings = company
    reports = [make_filing(client, lei, i, end) for i, end in filings.items()]
    return build_statement("income", lei, reports)


@pytest.mark.parametrize(
    ("company", "year", "expected"),
    [
        (AHOLD, 2025, -647 * M),
        (AHOLD, 2024, -562 * M),
        (LVMH, 2024, -792 * M),
        (LVMH, 2023, -935 * M),
    ],
)
def test_financial_result(
    client: XbrlFilingsClient, company: tuple[str, dict[str, str]], year: int, expected: float
) -> None:
    assert income(client, company).to_df().loc["financial_result", year] == pytest.approx(expected)


def test_financial_result_is_reported_signed_and_kept_with_its_concept(client: XbrlFilingsClient) -> None:
    details = income(client, LVMH).details
    row = details[(details["item"] == "financial_result") & (details["fiscal_year"] == 2024)].iloc[0]
    assert row["concept"] == "ifrs-full:FinanceIncomeCost"
    assert row["xbrl_value"] == -792 * M and row["sign"] == 1  # a net cost is tagged negative


def test_financial_result_is_never_derived(vinci_filings: list[Filing]) -> None:
    # Vinci reports finance income and costs but no net financial result: the line stays empty.
    df = build_statement("income", "VINCI", vinci_filings, include_empty=True).to_df()
    assert all(math.isnan(v) for v in df.loc["financial_result"])


def test_same_name_as_the_national_registries() -> None:
    assert metric_info("financial_result")[2] == "income"
