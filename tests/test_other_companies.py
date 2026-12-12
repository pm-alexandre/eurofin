"""Concept candidates that Vinci does not use, checked on real Bouygues and Eiffage filings."""

from __future__ import annotations

import pytest

from eurofin.sources.xbrl_filings import XbrlFilingsClient
from eurofin.statements import build_statement

from .conftest import BOUYGUES, EIFFAGE, make_filing

M = 1_000_000


def test_eiffage_uses_ifrs_revenue_concept(client: XbrlFilingsClient) -> None:
    filing = make_filing(client, *EIFFAGE)
    stmt = build_statement("income", "EIFFAGE", [filing])
    assert stmt.to_df().loc["revenue", 2023] == pytest.approx(22_369 * M)
    assert stmt.details.set_index("item").loc["revenue", "concept"] == "ifrs-full:Revenue"


def test_eiffage_dividends_prefer_financing_classification(client: XbrlFilingsClient) -> None:
    stmt = build_statement("cash_flow", "EIFFAGE", [make_filing(client, *EIFFAGE)])
    row = stmt.details.set_index("item").loc["dividends_paid"]
    assert row["concept"] == "ifrs-full:DividendsPaidClassifiedAsFinancingActivities"
    assert row["value"] == pytest.approx(-805 * M)


def test_bouygues_borrowings_and_dividends(client: XbrlFilingsClient) -> None:
    filing = make_filing(client, *BOUYGUES)
    balance = build_statement("balance", "BOUYGUES", [filing]).to_df()
    assert balance.loc["long_term_borrowings", 2024] == pytest.approx(10_467 * M)
    assert balance.loc["current_borrowings", 2024] == pytest.approx(416 * M)
    cash = build_statement("cash_flow", "BOUYGUES", [filing])
    assert cash.details.set_index("item").loc["dividends_paid", "concept"] == "ifrs-full:DividendsPaid"
    assert cash.to_df().loc["dividends_paid", 2024] == pytest.approx(-816 * M)
