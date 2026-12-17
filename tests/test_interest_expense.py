"""Interest expense of listed groups (ifrs-full:InterestExpense), from real reports.

Values were checked by hand against the published ESEF reports (amounts in brackets there,
positive in XBRL, hence ``sign=-1``):

- Ahold Delhaize, Annual Report 2025 (EUR million): "Interest expense" (350) in 2025, (340) in
  2024.
- Bouygues, 2024 universal registration document (EUR million): the company tags its "Charges
  financières" line with this element, (391) in 2024 and (387) in 2023.
- Also checked, not in the fixtures: Airbus 2025 "Interest expense" (770), 2024 (900).
"""

from __future__ import annotations

import pytest

from eurofin.sources.xbrl_filings import XbrlFilingsClient
from eurofin.statements import Statement, build_statement

from .conftest import BOUYGUES, make_filing

M = 1_000_000
AHOLD = ("724500C9GNBV20UYRX36", {"23719": "2025-12-28", "17058": "2024-12-29"})


def income(client: XbrlFilingsClient, lei: str, filings: dict[str, str]) -> Statement:
    return build_statement("income", lei, [make_filing(client, lei, i, end) for i, end in filings.items()])


@pytest.mark.parametrize(("year", "expected"), [(2025, -350 * M), (2024, -340 * M)])
def test_interest_expense_ahold(client: XbrlFilingsClient, year: int, expected: float) -> None:
    lei, filings = AHOLD
    assert income(client, lei, filings).to_df().loc["interest_expense", year] == pytest.approx(expected)


def test_interest_expense_bouygues(client: XbrlFilingsClient) -> None:
    lei, filing_id, end = BOUYGUES
    statement = income(client, lei, {filing_id: end})
    assert statement.to_df().loc["interest_expense", 2024] == pytest.approx(-391 * M)
    row = statement.details[statement.details["item"] == "interest_expense"].iloc[0]
    assert row["concept"] == "ifrs-full:InterestExpense"
    assert row["xbrl_value"] == 391 * M and row["sign"] == -1
