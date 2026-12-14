"""Consistency checks on real filings (trimmed fixtures) and on synthetic cases."""

from __future__ import annotations

from datetime import date

from eurofin.checks import check_statements
from eurofin.filing import Fact, Filing
from eurofin.sources.xbrl_filings import XbrlFilingsClient
from eurofin.statements import Statement, build_statement

from .conftest import make_filing

LVMH = ("IOG4E947OATN0KJYSD45", {"17700": "2024-12-31", "13156": "2023-12-31"})
PHILIPS = ("H1FJE8H61JGM1JSGM897", "23730", "2025-12-31")
TOTALENERGIES = ("529900S21EQ1BO4ESM68", "24364", "2025-12-31")


def statements(filings: list[Filing], name: str = "X") -> list[Statement]:
    return [build_statement(kind, name, filings) for kind in ("income", "balance", "cash_flow")]


def test_vinci_is_consistent(vinci_filings: list[Filing]) -> None:
    assert check_statements(statements(vinci_filings)) == []


def test_lvmh_2023_sign_error_is_reported(client: XbrlFilingsClient) -> None:
    # LVMH's FY2023 report tags net income attributable to NCI as -778 MEUR instead of +778 MEUR
    # (corrected in the FY2024 report's comparatives). eurofin keeps the value but flags it.
    lei, filings = LVMH
    stmts = statements([make_filing(client, lei, fid, end) for fid, end in filings.items()])
    issues = check_statements(stmts)
    assert [(i.fiscal_year, i.check) for i in issues] == [(2023, "identity")]
    assert "net income = group share + non-controlling interests" in issues[0].message
    assert "1,556,000,000" in issues[0].message
    assert "the sign of net_income_attributable_to_nci (-778,000,000) looks inverted" in issues[0].message
    assert stmts[0].to_df().loc["net_income_attributable_to_nci", 2023] == -778_000_000  # as published


def test_missing_year_is_reported(client: XbrlFilingsClient, vinci_filings: list[Filing]) -> None:
    gap = [f for f in vinci_filings if f.fiscal_year != 2024]
    issues = check_statements(statements(gap))
    assert [(i.fiscal_year, i.check) for i in issues] == [(None, "missing years")]
    assert "2024" in str(issues[0])


def test_outflow_reported_with_wrong_sign_is_reported() -> None:
    filing = Filing(id="1", lei="X", period_end=date(2024, 12, 31), json_url="/x.json")
    dims = {"concept": "ifrs-full:DividendsPaid", "period": "2024-01-01/2024-12-31", "unit": "iso4217:EUR"}
    filing._facts = [Fact.from_xbrl_json({"value": "-500", "decimals": 0, "dimensions": dims})]
    issues = check_statements([build_statement("cash_flow", "X", [filing])])
    assert [(i.fiscal_year, i.check) for i in issues] == [(2024, "sign")]
    assert "dividends_paid is positive" in issues[0].message


def test_nil_revenue_is_not_a_sign_error_but_negative_revenue_is() -> None:
    def revenue(value: str) -> list[str]:
        filing = Filing(id="1", lei="X", period_end=date(2024, 12, 31), json_url="/x.json")
        dims = {"concept": "ifrs-full:Revenue", "period": "2024-01-01/2024-12-31", "unit": "iso4217:EUR"}
        filing._facts = [Fact.from_xbrl_json({"value": value, "decimals": 0, "dimensions": dims})]
        return [i.message for i in check_statements([build_statement("income", "X", [filing])])]

    assert revenue("0") == []  # a dormant company
    assert revenue("-5") == ["revenue is negative (-5)"]


def test_philips_continuing_operations_cash_flow_is_a_distinct_line(client: XbrlFilingsClient) -> None:
    cash = build_statement("cash_flow", "PHILIPS", [make_filing(client, *PHILIPS)]).to_df()
    assert "operating_cash_flow" not in cash.index  # never filled with a different concept
    assert cash.loc["operating_cash_flow_continuing", 2025] == 1_172_000_000


def test_totalenergies_reports_in_usd(client: XbrlFilingsClient) -> None:
    stmts = statements([make_filing(client, *TOTALENERGIES)], "TotalEnergies SE")
    assert all(s.currencies == ["USD"] for s in stmts)
    assert check_statements(stmts) == []


def test_lines_outside_subtotals_are_not_an_inconsistency() -> None:
    # Volvo FY2025 (SEK bn): provisions (33.93) are shown apart from current and non-current
    # liabilities, so equity + current + non-current = 614.66 < total 648.59. That is allowed;
    # subtotals exceeding the total are not.
    def balance(total: str) -> Statement:
        filing = Filing(id="1", lei="X", period_end=date(2025, 12, 31), json_url="/x.json")
        values = {
            "EquityAndLiabilities": total,
            "Equity": "178480000000",
            "CurrentLiabilities": "250870000000",
            "NoncurrentLiabilities": "185310000000",
        }
        filing._facts = [
            Fact.from_xbrl_json(
                {
                    "value": v,
                    "decimals": -6,
                    "dimensions": {
                        "concept": f"ifrs-full:{c}",
                        "period": "2026-01-01T00:00:00",
                        "unit": "iso4217:SEK",
                    },
                }
            )
            for c, v in values.items()
        ]
        return build_statement("balance", "X", [filing])

    assert check_statements([balance("648590000000")]) == []
    issues = check_statements([balance("600000000000")])
    assert [(i.fiscal_year, i.check) for i in issues] == [(2025, "identity")]
