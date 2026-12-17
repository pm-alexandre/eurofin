"""Depreciation, amortisation and impairment on one line, from real reports.

``ifrs-full:DepreciationAmortisationAndImpairmentLossReversalOfImpairmentLossRecognisedInProfitOrLoss``
was checked by hand against the income statements of the published ESEF reports (in brackets
there, positive in XBRL, hence ``sign=-1``):

- Heineken, Annual Report 2025 (EUR million): "Amortisation, depreciation and impairments"
  (2,609) in 2025 and (2,605) in 2024; the 2024 figure is the same in Heineken's 2024 report,
  which is in the fixtures.
- Also checked, not in the fixtures: Equinor 2025 (USD million) "Avskrivninger, amortiseringer
  og netto nedskrivninger" (12,318), 2024 (9,835).
"""

from __future__ import annotations

import math

import pytest

from eurofin.sources.xbrl_filings import XbrlFilingsClient
from eurofin.statements import Statement, build_statement

from .conftest import make_filing

M = 1_000_000
HEINEKEN = "724500K5PTPSST86UQ23"


def income(client: XbrlFilingsClient) -> Statement:
    filing = make_filing(client, HEINEKEN, "17066", "2024-12-31")
    return build_statement("income", HEINEKEN, [filing], include_empty=True)


def test_depreciation_amortisation_and_impairment(client: XbrlFilingsClient) -> None:
    statement = income(client)
    assert statement.to_df().loc["depreciation_amortisation_impairment", 2024] == pytest.approx(-2_605 * M)
    row = statement.details[statement.details["item"] == "depreciation_amortisation_impairment"].iloc[0]
    assert row["xbrl_value"] == 2_605 * M and row["sign"] == -1


def test_never_used_for_depreciation_without_impairment(client: XbrlFilingsClient) -> None:
    assert math.isnan(income(client).to_df().loc["depreciation_amortisation", 2024])
