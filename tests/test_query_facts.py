"""Raw fact queries: Filing.query, load_report, `eurofin facts` and the query_facts MCP tool.

Values from Vinci's ESEF annual report for fiscal 2024: revenue from contracts with customers
72,459 MEUR (2023 comparative: 69,619 MEUR), as hand-checked in test_statements_vinci.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

import eurofin.company
from eurofin.company import load_report
from eurofin.exceptions import NoFilingsFound
from eurofin.filing import FACT_COLUMNS, Filing

M = 1_000_000
IFRS_REVENUE = "ifrs-full:RevenueFromContractsWithCustomers"


@pytest.fixture
def report(vinci_filings: list[Filing]) -> Filing:
    return next(f for f in vinci_filings if f.fiscal_year == 2024)


def test_search_and_periods(report: Filing) -> None:
    own = report.query("revenue contracts customers", own_year=True)
    assert own.columns.tolist() == FACT_COLUMNS
    ifrs = own[own["concept"] == IFRS_REVENUE]
    assert ifrs["value"].tolist() == [72_459 * M] and ifrs["unit"].iloc[0] == "iso4217:EUR"
    assert own["concept"].str.startswith("VINCI:").any()  # Vinci's own extension concepts too
    every = report.query("RevenueFromContractsWithCustomers")
    assert every[every["concept"] == IFRS_REVENUE]["value"].tolist() == [72_459 * M, 69_619 * M]
    assert 72_459 * M in report.query(IFRS_REVENUE, own_year=True)["value"].tolist()
    assert report.query("no such concept anywhere").empty
    assert report.query("revenue", dimensional=True).empty  # Vinci tags no revenue breakdown


def test_totals_and_breakdowns(report: Filing) -> None:
    totals = report.query(dimensional=False)
    breakdowns = report.query(dimensional=True)
    assert (totals["dimensions"] == "").all() and (breakdowns["dimensions"] != "").all()
    assert breakdowns["dimensions"].str.contains("ifrs-full:ComponentsOfEquityAxis=").any()
    everything = report.query()
    assert len(everything) == len(totals) + len(breakdowns)
    assert not everything.duplicated().any()
    numeric = report.query(text=False)
    assert all(isinstance(v, float) or v is None for v in numeric["value"])


def test_load_report_picks_the_year(monkeypatch: pytest.MonkeyPatch, vinci_filings: list[Filing]) -> None:
    calls: list[dict[str, Any]] = []

    def fake(company: object, years: int | None = None, **kwargs: Any) -> SimpleNamespace:
        calls.append({"years": years, **kwargs})
        start = kwargs.get("start")
        return SimpleNamespace(filings=[f for f in vinci_filings if start is None or f.fiscal_year == start])

    monkeypatch.setattr(eurofin.company, "load_financials", fake)
    company = SimpleNamespace(name="VINCI")
    assert load_report(company, 2023).fiscal_year == 2023  # type: ignore[arg-type]
    assert load_report(company).fiscal_year == 2025  # type: ignore[arg-type]
    with pytest.raises(NoFilingsFound, match="2019"):
        load_report(company, 2019)  # type: ignore[arg-type]
    assert calls[0]["start"] == calls[0]["end"] == 2023


def test_registries_without_xbrl_say_where_to_look(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = SimpleNamespace(name="ACME", filings=[object()])
    monkeypatch.setattr(eurofin.company, "load_financials", lambda *a, **k: fake)
    with pytest.raises(ValueError, match="details"):
        load_report(fake)  # type: ignore[arg-type]


def test_cli_and_mcp(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, report: Filing) -> None:
    from typer.testing import CliRunner

    import eurofin.cli
    import eurofin.mcp_server
    from eurofin.cli import app

    from .test_mcp_server import call

    company = SimpleNamespace(name="VINCI")
    for module in (eurofin.cli, eurofin.mcp_server):
        monkeypatch.setattr(module, "open_company", lambda *a, **k: company)
        monkeypatch.setattr(module, "load_report", lambda *a, **k: report)
    out = tmp_path / "facts.csv"
    result = CliRunner().invoke(app, ["facts", "vinci", "revenue", "-o", str(out)], env={"COLUMNS": "200"})
    assert result.exit_code == 0, result.output
    assert "72,459,000,000" in result.output and "fiscal 2024" in result.output
    assert "72459000000" in out.read_text()
    result = CliRunner().invoke(app, ["facts", "vinci", "zzz no match"])
    assert result.exit_code == 1 and "Try fewer words" in result.output

    error, payload = call("query_facts", {"company": "vinci", "search": IFRS_REVENUE})
    assert not error, payload
    assert payload["fiscal_year"] == 2024 and payload["count"] == len(payload["facts"])
    assert {f["value"] for f in payload["facts"] if f["concept"] == IFRS_REVENUE} == {72_459 * M}
    error, payload = call("query_facts", {"company": "vinci", "limit": 0})
    assert not error and payload["facts"] == [] and payload["count"] > 0
