from __future__ import annotations

import logging
from datetime import date
from typing import Any

import pytest

from eurofin.filing import Fact, Filing, parse_period

FY = "2024-01-01T00:00:00/2025-01-01T00:00:00"
H1 = "2024-01-01T00:00:00/2024-07-01T00:00:00"
CLOSE = "2025-01-01T00:00:00"


def raw(concept: str, period: str, value: str | None, decimals: int = -6, **dims: str) -> dict[str, Any]:
    base = {"concept": f"ifrs-full:{concept}", "entity": "scheme:X", "period": period, "unit": "iso4217:EUR"}
    return {"value": value, "decimals": decimals, "dimensions": {**base, **dims}}


def filing_with(facts: list[dict[str, Any]]) -> Filing:
    filing = Filing(id="1", lei="X", period_end=date(2024, 12, 31), json_url="/x.json")
    filing._facts = [Fact.from_xbrl_json(f) for f in facts]
    return filing


def test_parse_period_duration_end_is_exclusive() -> None:
    assert parse_period(FY) == (date(2024, 1, 1), date(2024, 12, 31))


def test_parse_period_instant() -> None:
    assert parse_period(CLOSE) == (None, date(2024, 12, 31))


def test_parse_period_date_only_is_inclusive() -> None:
    assert parse_period("2024-12-31") == (None, date(2024, 12, 31))


def test_fact_keeps_full_units_and_metadata() -> None:
    fact = Fact.from_xbrl_json(raw("Revenue", FY, "72459000000", decimals=-6))
    assert fact.value == 72_459_000_000.0
    assert fact.decimals == -6
    assert fact.currency == "EUR"
    assert not fact.is_instant
    assert fact.dimensions == {}


def test_text_fact_is_not_converted() -> None:
    fact = Fact.from_xbrl_json({"value": "VINCI", "dimensions": {"concept": "ifrs-full:Name", "period": FY}})
    assert fact.value == "VINCI"
    assert fact.currency is None


def test_fact_ignores_dimensional_values() -> None:
    filing = filing_with(
        [
            raw(
                "ProfitLoss",
                FY,
                "100",
                **{"ifrs-full:ComponentsOfEquityAxis": "ifrs-full:IssuedCapitalMember"},
            ),
            raw("ProfitLoss", FY, "500"),
        ]
    )
    fact = filing.fact("ifrs-full:ProfitLoss", instant=False)
    assert fact is not None and fact.value == 500.0


def test_fact_ignores_non_annual_durations_and_wrong_period_type() -> None:
    filing = filing_with([raw("ProfitLoss", H1, "200"), raw("Assets", FY, "1")])
    assert filing.fact("ifrs-full:ProfitLoss", instant=False) is None
    assert filing.fact("ifrs-full:Assets", instant=True) is None


def test_fact_ignores_prior_year_comparatives() -> None:
    filing = filing_with([raw("Assets", "2024-01-01T00:00:00", "90"), raw("Assets", CLOSE, "120")])
    fact = filing.fact("ifrs-full:Assets", instant=True)
    assert fact is not None and fact.value == 120.0


def test_missing_concept_returns_none() -> None:
    assert filing_with([]).fact("ifrs-full:Revenue", instant=False) is None


def test_conflicting_duplicates_warn_and_keep_most_precise(caplog: pytest.LogCaptureFixture) -> None:
    filing = filing_with(
        [raw("Revenue", FY, "1000000000", decimals=-6), raw("Revenue", FY, "1200000000", decimals=0)]
    )
    with caplog.at_level(logging.WARNING):
        fact = filing.fact("ifrs-full:Revenue", instant=False)
    assert fact is not None and fact.value == 1_200_000_000.0
    assert "conflicting values" in caplog.text


def test_consistent_duplicates_do_not_warn(caplog: pytest.LogCaptureFixture) -> None:
    filing = filing_with(
        [raw("Revenue", FY, "1000000000", decimals=-6), raw("Revenue", FY, "1000200000", decimals=-6)]
    )
    with caplog.at_level(logging.WARNING):
        filing.fact("ifrs-full:Revenue", instant=False)
    assert caplog.text == ""
