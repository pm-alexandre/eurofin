"""MCP server tested end to end through the SDK's in-process client."""

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
from typing import Any

import pytest
from mcp import Client

from eurofin.exceptions import SourceUnavailable
from eurofin.mcp_server import server
from eurofin.sources.xbrl_filings import XbrlFilingsClient


def call(tool: str, arguments: dict[str, Any] | None = None) -> tuple[bool, Any]:
    async def run() -> tuple[bool, Any]:
        async with Client(server) as client:
            result = await client.call_tool(tool, arguments or {})
            if result.is_error:
                return True, result.content[0].text  # type: ignore[union-attr]
            payload = result.structured_content
            if payload is not None and set(payload) == {"result"}:
                payload = payload["result"]
            return False, payload if payload is not None else json.loads(result.content[0].text)  # type: ignore[union-attr]

    return asyncio.run(run())


def test_tools_are_listed() -> None:
    async def run() -> list[str]:
        async with Client(server) as client:
            return [t.name for t in (await client.list_tools()).tools]

    assert set(asyncio.run(run())) == {
        "search_company",
        "get_statement",
        "compare_companies",
        "get_ratios",
        "get_history",
        "list_line_items",
        "list_countries",
        "latest_filings",
        "get_report_notes",
        "get_company_info",
        "screen_companies",
        "find_company",
        "query_facts",
    }


def test_list_line_items() -> None:
    error, items = call("list_line_items")
    assert not error
    revenue = next(i for i in items if i["item"] == "revenue")
    assert revenue["ifrs_concepts"] == ["ifrs-full:Revenue", "ifrs-full:RevenueFromContractsWithCustomers"]


def test_unknown_metric_is_a_clear_tool_error() -> None:
    error, message = call("compare_companies", {"companies": ["Vinci"], "metric": "revenu"})
    assert error
    assert "Did you mean: revenue" in message


@pytest.mark.vcr
def test_get_statement_vinci(cache_dir: Path) -> None:
    error, payload = call("get_statement", {"company": "Vinci", "statement": "income", "years": 3})
    assert not error, payload
    assert payload["lei"] == "213800WFQ334R8UXUG83"
    assert payload["fiscal_years"] == [2023, 2024, 2025]
    revenue = next(i for i in payload["items"] if i["item"] == "revenue")
    assert revenue["values"]["2024"] == 72_459_000_000
    assert revenue["xbrl_concepts"] == ["ifrs-full:RevenueFromContractsWithCustomers"]
    assert all(url.startswith("https://filings.xbrl.org/") for url in payload["source"])
    assert len(payload["source"]) == 3


@pytest.mark.vcr
def test_compare_only_returns_available_years(cache_dir: Path) -> None:
    error, payload = call(
        "compare_companies", {"companies": ["Vinci", "Eiffage"], "metric": "revenue", "years": 1}
    )
    assert not error, payload
    assert payload["values"] == {"VINCI": {"2025": 75_372_000_000}, "EIFFAGE": {"2023": 22_369_000_000}}


@pytest.mark.vcr
def test_get_statement_returns_data_quality_warnings(cache_dir: Path) -> None:
    error, payload = call("get_statement", {"company": "IOG4E947OATN0KJYSD45", "years": 2})
    assert not error, payload
    assert len(payload["warnings"]) == 1 and payload["warnings"][0].startswith("2023: net income")


@pytest.mark.vcr
def test_company_not_found_message_reaches_the_assistant() -> None:
    error, message = call("get_statement", {"company": "zzzznotacompany"})
    assert error
    assert "No company found" in message


@pytest.mark.vcr
def test_get_statement_year_range(cache_dir: Path) -> None:
    args = {"company": "Vinci", "statement": "balance", "start_year": 2024, "end_year": 2025}
    error, payload = call("get_statement", args)
    assert not error, payload
    assert payload["fiscal_years"] == [2024, 2025]


@pytest.mark.vcr
def test_get_full_statement(cache_dir: Path) -> None:
    args = {"company": "Vinci", "statement": "income", "years": 2, "full": True}
    error, payload = call("get_statement", args)
    assert not error, payload
    assert payload["items"][0] == {
        "label": "Profit or loss:",
        "depth": 0,
        "heading": True,
        "xbrl_concept": "ifrs-full:IncomeStatementAbstract",
    }
    expense = next(i for i in payload["items"] if i["label"] == "Operating expense")
    assert expense["values"]["2024"] == -63_770_000_000
    assert expense["xbrl_concept"] == "ifrs-full:OperatingExpense"


@pytest.mark.vcr("test_get_statement_vinci.yaml")
def test_an_outage_is_reported_with_the_figures(cache_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    question = {"company": "Vinci", "statement": "income", "years": 3}
    _, before = call("get_statement", question)
    assert not any("does not answer" in w for w in before["warnings"])

    def down(*_: Any, **__: Any) -> None:
        raise SourceUnavailable("filings.xbrl.org does not answer (ConnectError).")

    monkeypatch.setattr(XbrlFilingsClient, "_get", down)
    for path in cache_dir.rglob("xf-*"):
        os.utime(path, (1_700_000_000, 1_700_000_000))
    _, after = call("get_statement", question)
    assert after["items"] == before["items"]
    for tool, arguments in {
        "get_statement": question,
        "compare_companies": {"companies": ["Vinci"], "metric": "revenue"},
        "get_ratios": {"company": "Vinci"},
        "get_history": {"company": "Vinci", "metric": "revenue", "start_year": 2024},
    }.items():
        error, payload = call(tool, arguments)
        assert not error, payload
        assert [w for w in payload["warnings"] if "VINCI's list of reports was saved on 2023-11-14" in w], (
            tool
        )

    error, message = call("get_statement", {"company": "Heineken", "statement": "income"})
    assert error and "does not answer" in message


@pytest.mark.vcr
def test_get_ratios(cache_dir: Path) -> None:
    error, payload = call("get_ratios", {"company": "Vinci", "years": 2})
    assert not error, payload
    assert payload["accounts"] == "consolidated" and payload["currency"] == ["EUR"]
    margin = next(r for r in payload["ratios"] if r["ratio"] == "operating_margin")
    assert margin["formula"] == "operating_income / revenue" and margin["unit"] == "percent"
    assert margin["values"]["2024"] == pytest.approx(8_783 / 72_459)
    tax = next(r for r in payload["ratios"] if r["ratio"] == "effective_tax_rate")
    assert tax["values"]["2024"] is None  # not reported: never estimated


def test_ratios_are_listed_as_metrics() -> None:
    error, items = call("list_line_items")
    assert not error
    margin = next(i for i in items if i["item"] == "operating_margin")
    assert margin == {
        "item": "operating_margin",
        "label": "Operating margin",
        "statement": "ratio",
        "formula": "operating_income / revenue",
        "unit": "percent",
    }
