from eurofin.sources.xbrl_filings import REVENUE_CONCEPTS, first_fact, get_fact

FY2025 = "2025-01-01T00:00:00/2026-01-01T00:00:00"
FY2024 = "2024-01-01T00:00:00/2025-01-01T00:00:00"


def _fact(concept: str, period: str, value: str, **extra: str) -> dict:
    dims = {"concept": concept, "entity": "scheme:LEI", "period": period, "unit": "iso4217:EUR"}
    return {"value": value, "dimensions": {**dims, **extra}}


REPORT = {
    "facts": {
        "f1": _fact("ifrs-full:ProfitLoss", FY2025, "100", **{"ifrs-full:ComponentsOfEquityAxis": "x"}),
        "f2": _fact("ifrs-full:ProfitLoss", FY2025, "500"),
        "f3": _fact("ifrs-full:ProfitLoss", FY2024, "400"),
        "f4": _fact("ifrs-full:RevenueFromContractsWithCustomers", FY2025, "7000"),
    }
}


def test_get_fact_ignores_dimensional_facts():
    assert get_fact(REPORT, "ifrs-full:ProfitLoss", 2025) == 500.0


def test_get_fact_selects_year():
    assert get_fact(REPORT, "ifrs-full:ProfitLoss", 2024) == 400.0


def test_get_fact_missing_returns_none():
    assert get_fact(REPORT, "ifrs-full:ProfitLoss", 2023) is None


def test_first_fact_falls_back_to_next_concept():
    assert first_fact(REPORT, REVENUE_CONCEPTS, 2025) == (
        "ifrs-full:RevenueFromContractsWithCustomers",
        7000.0,
    )
