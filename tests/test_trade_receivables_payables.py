"""Trade receivables and payables alone (customers, suppliers), from real reports.

Values were checked by hand against the balance sheets of the published ESEF reports:

- Novo Nordisk, Annual Report 2025 (DKK million): trade receivables 70,856, trade payables
  19,758. Annual Report 2024: trade receivables 71,949, trade payables 28,846 (the 2025 report
  shows 17,140 for 2024 after a reclassification; each year comes from its own report).
- Also checked, not in the fixtures: Stellantis 2025 (EUR million) trade receivables 5,662 and
  trade payables 29,999.
"""

from __future__ import annotations

import pytest

from eurofin.sources.xbrl_filings import XbrlFilingsClient
from eurofin.statements import build_statement

from .conftest import make_filing

M = 1_000_000
NOVO = "549300DAQ1CVT6CXN342"


@pytest.mark.parametrize(
    ("item", "year", "expected"),
    [
        ("current_trade_receivables", 2025, 70_856 * M),
        ("current_trade_receivables", 2024, 71_949 * M),
        ("current_trade_payables", 2025, 19_758 * M),
        ("current_trade_payables", 2024, 28_846 * M),  # as published in the 2024 report
    ],
)
def test_trade_receivables_and_payables_alone(
    client: XbrlFilingsClient, item: str, year: int, expected: float
) -> None:
    filings = [
        make_filing(client, NOVO, "24266", "2025-12-31"),
        make_filing(client, NOVO, "17554", "2024-12-31"),
    ]
    balance = build_statement("balance", NOVO, filings)
    assert balance.to_df().loc[item, year] == pytest.approx(expected)
    row = balance.details[(balance.details["item"] == item) & (balance.details["fiscal_year"] == year)].iloc[
        0
    ]
    assert row["sign"] == 1
