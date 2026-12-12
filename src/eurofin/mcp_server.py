"""MCP server exposing eurofin to AI assistants (Claude Desktop, IDEs...).

Start it with ``eurofin mcp`` (stdio transport). Logs go to stderr: stdout is the protocol channel.

Note: the official MCP Python SDK 2.x renamed ``FastMCP`` to ``MCPServer``.
"""

from __future__ import annotations

import logging
import math
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any, Literal

import httpx
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from eurofin import __version__
from eurofin.company import Company, compare
from eurofin.concepts import LINE_ITEMS, get_item
from eurofin.exceptions import EurofinError
from eurofin.sources.xbrl_filings import XbrlFilingsClient
from eurofin.statements import Statement

server = MCPServer(
    name="eurofin",
    version=__version__,
    instructions=(
        "Financial statements of EU-listed companies from their official ESEF (XBRL) annual reports. "
        "Amounts are in full currency units (not millions) unless the item is per share. "
        "Expenses and cash outflows are negative. A null or missing value means the company does not report "
        "that IFRS item for that year: never guess it. Use list_line_items to know which metrics exist. "
        "When get_statement returns warnings, mention them: the published data itself is inconsistent."
    ),
)

_STATEMENT_METHODS = {"income": "income_statement", "balance": "balance_sheet", "cash_flow": "cash_flow"}


@contextmanager
def _tool_errors() -> Iterator[None]:
    """Send expected failures to the assistant as clear tool errors instead of opaque crashes."""
    try:
        yield
    except (EurofinError, ValueError) as exc:
        raise ToolError(str(exc)) from exc
    except httpx.HTTPError as exc:
        raise ToolError(f"Could not reach filings.xbrl.org ({type(exc).__name__}); try again later.") from exc


def _num(value: Any) -> float | None:
    return None if value is None or (isinstance(value, float) and math.isnan(value)) else float(value)


def _statement_payload(stmt: Statement) -> list[dict[str, Any]]:
    labels = {i.name: i.label for i in LINE_ITEMS}
    concepts = stmt.details.groupby("item")["concept"].agg(lambda s: sorted(set(s)))
    return [
        {
            "item": str(item),
            "label": labels[str(item)],
            "values": {str(year): _num(v) for year, v in row.items()},
            "xbrl_concepts": concepts.get(item, []),
        }
        for item, row in stmt.to_df().iterrows()
    ]


@server.tool()
def search_company(name: str, country: str | None = None) -> list[dict[str, str]]:
    """Search EU-listed companies by (part of) their name. Returns name and LEI.

    Args:
        name: Part of the company name, case-insensitive (e.g. "vinci").
        country: Optional ISO 3166 alpha-2 country code to narrow results (e.g. "FR").
    """
    with _tool_errors():
        return XbrlFilingsClient().search_entities(name, country=country)


def _span(years: int, start_year: int | None, end_year: int | None) -> int | None:
    """Number of years to ask for: all of the range when start_year is given, else 1 to 10."""
    return None if start_year is not None else max(1, min(years, 10))


@server.tool()
def get_statement(
    company: str,
    statement: Literal["income", "balance", "cash_flow"] = "income",
    years: int = 3,
    start_year: int | None = None,
    end_year: int | None = None,
) -> dict[str, Any]:
    """Get a normalised financial statement of a company over several fiscal years.

    Args:
        company: Company name (e.g. "Vinci") or 20-character LEI.
        statement: "income" (income statement), "balance" (balance sheet) or "cash_flow".
        years: Number of most recent fiscal years (1 to 10); ignored when start_year is given.
        start_year: First fiscal year wanted, e.g. 2021 (reports exist from fiscal 2020 at best).
        end_year: Last fiscal year wanted; defaults to the latest available.
    """
    with _tool_errors():
        target = Company(company)
        fin = target.financials(_span(years, start_year, end_year), start=start_year, end=end_year)
        stmt: Statement = getattr(fin, _STATEMENT_METHODS[statement])()
        issues = fin.check()
    return {
        "company": target.name,
        "lei": target.lei,
        "statement": statement,
        "currency": stmt.currencies,
        "units": "full currency units; *_per_share / eps items in currency per share",
        "fiscal_years": [int(c) for c in stmt.to_df().columns],
        "items": _statement_payload(stmt),
        "source": [f.viewer_url for f in fin.filings if f.viewer_url],
        # Inconsistencies in the published data (values are returned as published, never corrected).
        "warnings": [str(i) for i in issues],
    }


@server.tool()
def compare_companies(
    companies: list[str],
    metric: str = "revenue",
    years: int = 3,
    start_year: int | None = None,
    end_year: int | None = None,
) -> dict[str, Any]:
    """Compare one financial metric across several companies.

    Args:
        companies: Company names or LEIs (e.g. ["Vinci", "Bouygues", "Eiffage"]).
        metric: Line item name such as "revenue", "net_income", "total_assets" (see list_line_items).
        years: Number of most recent fiscal years per company (1 to 10); ignored when start_year is given.
        start_year: First fiscal year wanted, e.g. 2021.
        end_year: Last fiscal year wanted; defaults to the latest available.
    """
    with _tool_errors():
        item = get_item(metric)
        table = compare(
            companies, item.name, years=_span(years, start_year, end_year), start=start_year, end=end_year
        )
    return {
        "metric": item.name,
        "label": item.label,
        "per_share": item.per_share,
        "values": {
            # Only years with a reported value: other years are outside the company's window or unreported.
            str(company): {str(year): _num(v) for year, v in row.dropna().items()}
            for company, row in table.iterrows()
        },
    }


@server.tool()
def list_line_items() -> list[dict[str, Any]]:
    """List every available metric (line item) with its statement and the IFRS concepts it maps to."""
    return [
        {"item": i.name, "label": i.label, "statement": i.statement, "ifrs_concepts": list(i.concepts)}
        for i in LINE_ITEMS
    ]


def run() -> None:
    """Run the server over stdio (logs on stderr)."""
    logging.basicConfig(level=logging.WARNING, stream=sys.stderr)
    server.run("stdio")
