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
from mcp.types import ToolAnnotations

from eurofin import __version__
from eurofin._growth import growth as _growth
from eurofin.belgian import BelgianCompany
from eurofin.company import (
    Company,
    Financials,
    _check_history_args,
    compare,
    load_facts,
    load_financials,
    load_report,
)
from eurofin.concepts import (
    BE_LINE_ITEMS,
    DK_LINE_ITEMS,
    EE_LINE_ITEMS,
    FI_LINE_ITEMS,
    LINE_ITEMS,
    LU_LINE_ITEMS,
    LV_LINE_ITEMS,
    NO_LINE_ITEMS,
    RO_LINE_ITEMS,
    SK_LINE_ITEMS,
    UK_LINE_ITEMS,
    cerfa_formula,
    french_items_all,
    metric_info,
)
from eurofin.danish import DanishCompany
from eurofin.estonian import EstonianCompany
from eurofin.exceptions import EurofinError
from eurofin.find import find_company as _find_company
from eurofin.finnish import FinnishCompany
from eurofin.french import FrenchCompany, mixed_accounts_warning, open_company
from eurofin.latest import latest_filings as _latest_filings
from eurofin.latvian import LatvianCompany
from eurofin.luxembourg import LuxembourgCompany
from eurofin.norwegian import NorwegianCompany
from eurofin.ratios import RATIOS
from eurofin.romanian import RomanianCompany
from eurofin.screener import screen as _screen
from eurofin.slovak import SlovakCompany
from eurofin.sources.ariregister import AriregisterClient
from eurofin.sources.brreg import BrregClient
from eurofin.sources.companies_house import CompaniesHouseClient
from eurofin.sources.cvr_search import DanishCompanySearch
from eurofin.sources.nbb import NbbClient
from eurofin.sources.prh import PrhClient
from eurofin.sources.recherche_entreprises import FrenchCompanySearch
from eurofin.sources.ruz import RuzClient
from eurofin.sources.statec import StatecClient
from eurofin.sources.ur import UrClient
from eurofin.sources.xbrl_filings import XbrlFilingsClient
from eurofin.statements import Statement
from eurofin.uk import UKCompany

# Every tool only looks things up: clients can then run them without asking each time.
LOOKUP = ToolAnnotations(read_only_hint=True, open_world_hint=True)

server = MCPServer(
    name="eurofin",
    version=__version__,
    instructions=(
        "Financial statements of EU-listed companies from their official ESEF (XBRL) annual reports "
        "(source 'esef', consolidated IFRS), and of any French company from the annual accounts filed "
        "with the commercial courts (source 'inpi', statutory French GAAP accounts of the legal entity, "
        "by SIREN; a group's consolidated accounts with consolidated=true), and of Danish companies from "
        "the reports filed with the Danish Business Authority (source 'dk', by CVR number written "
        "'DK:54562519'; name search needs CVR register credentials): consolidated IFRS accounts of "
        "groups, listed or not, else Danish GAAP group or company accounts; the 'accounts' field of "
        "results says which. Finnish companies come from the statements filed digitally with the Finnish "
        "Trade Register (source 'fi', by Business ID written 'FI:0681365-1', found by name with "
        "search_company source 'fi'): statutory accounts of the company itself, mostly small and "
        "medium-sized companies, from 2021. Slovak companies come from the Register of Financial "
        "Statements (source 'sk', by IČO written 'SK:00681300'; no name search): statutory Slovak GAAP "
        "accounts from 2014; companies reporting under IFRS file PDFs only, so their years have no "
        "figures. Latvian companies come from the annual reports the Register of Enterprises publishes as"
        " open data (source 'lv', by registration number written 'LV:40003032949', found by name with "
        "search_company source 'lv'): the company's own accounts, or with consolidated=true a group's "
        "consolidated accounts, from 2006. Estonian companies come from the key figures of the annual "
        "reports the e-Business Register publishes as open data (source 'ee', by registry code written "
        "'EE:10238429', found by name with search_company source 'ee'): about 15 key figures of the "
        "company or, with consolidated=true, the group, from 2019; IFRS filers give only revenue and "
        "total assets. UK companies come from the accounts they file with Companies House (source "
        "'gb', by company number written 'GB:00445790', found by name with search_company source "
        "'gb'; the server needs a Companies House API key): the UK balance sheet format (fixed and "
        "current assets, creditors, net assets, no total assets) for nearly every company, the "
        "income statement when the company filed one (medium and large companies), in the report's "
        "currency (GBP, sometimes USD or EUR). Romanian companies come from the key figures of the "
        "annual accounts ANAF "
        "publishes (source 'ro', by fiscal code written 'RO:160796'; no name search): turnover, total "
        "income and expenses, gross and net profit, fixed and current assets, debts, equity, from "
        "2019, in lei. Norwegian companies come from the Register of Company Accounts (source 'no', by "
        "organisation number written 'NO:923609016', found by name with search_company source 'no'): "
        "the last three years filed, the company's own accounts or with consolidated=true a parent "
        "company's group accounts, in the accounts' currency (NOK, sometimes USD or EUR). Belgian "
        "companies come from the annual accounts filed with the National Bank of Belgium (source 'be', "
        "by enterprise number written 'BE:0403170701', found by name with search_company source 'be'): "
        "income statement and balance sheet of the company itself, to the cent, for accounts filed in "
        "the structured format since 2022 (group accounts are PDF only). Luxembourg companies come "
        "from STATEC's open data of the accounts filed through eCDF (source 'lu', by RCS number written "
        "'LU:B10807'): balance sheet and, unless kept confidential, income statement of the company itself, "
        "to the cent, charges negative as filed; the first look-up downloads a yearly file once "
        "(about 250 MB, a few minutes). "
        "Amounts are in full currency units (not millions) unless the "
        "item is per share. Expenses and cash outflows are negative. A null or missing value means the "
        "company does not report that IFRS item for that year: never guess it. Use list_countries for "
        "country codes and registry number formats, and list_line_items to "
        "know which metrics exist. When a tool returns warnings, mention them: the published data "
        "itself is inconsistent, or newer reports may be missing. Use "
        "get_ratios for margins and returns rather than computing them yourself; quote its formula when "
        "you report a ratio. For listed companies, get_report_notes "
        "reads the notes to the accounts (income tax, segments, goodwill, risks, accounting policies...) "
        "as tagged in the annual report, and get_company_info gives the legal form, address and "
        "activities: quote them rather than relying on memory."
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


def _outages(target: object) -> list[str]:
    """What to tell the user when a listed company's reports come from an old list (server down)."""
    return [str(note) for note in target.outage_notes()] if isinstance(target, Company) else []


def _num(value: Any) -> float | None:
    return None if value is None or (isinstance(value, float) and math.isnan(value)) else float(value)


def _full_payload(stmt: Statement) -> list[dict[str, Any]]:
    assert stmt.outline is not None
    table = stmt.to_df()
    payload = []
    for line in stmt.outline.to_dict("records"):
        entry: dict[str, Any] = {"label": str(line["item"]), "depth": int(line["depth"])}
        if line["abstract"]:
            entry["heading"] = True
        else:
            entry["values"] = {str(y): _num(v) for y, v in table.loc[str(line["item"])].items()}
        entry["xbrl_concept"] = str(line["concept"])
        payload.append(entry)
    return payload


def _statement_payload(stmt: Statement) -> list[dict[str, Any]]:
    if stmt.outline is not None:
        return _full_payload(stmt)
    labels = stmt.labels()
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


@server.tool(annotations=LOOKUP)
def search_company(
    name: str,
    country: str | None = None,
    source: Literal["esef", "inpi", "dk", "fi", "lv", "ee", "gb", "no", "be", "lu", "sk"] = "esef",
) -> list[dict[str, Any]]:
    """Search companies by (part of) their name.

    Args:
        name: Part of the company name, case-insensitive (e.g. "vinci").
        country: Optional ISO 3166 alpha-2 country code to narrow listed companies (e.g. "FR").
        source: "esef" for EU-listed companies (returns name and LEI); "inpi" for any French
            company, listed or not (returns name, SIREN, postcode, city, size category and
            latest revenue in euros), largest companies first; "dk" for Danish companies (returns
            name, CVR as "DK:<number>" to pass to the other tools, form, city, industry, status;
            needs CVR register credentials on the server); "fi" for Finnish companies (returns
            name, Business ID as "FI:<number>", form, city, industry, status; no account needed);
            "lv" for Latvian companies (returns name, registration number as "LV:<number>", legal
            form, registration date, status; no account needed); "ee" for Estonian companies
            (returns name, registry code as "EE:<number>", form, status, registration date; the
            first search downloads the register, about 20 MB); "gb" for UK companies (returns
            name, company number as "GB:<number>", status, type, incorporation date, address;
            needs a Companies House API key on the server); "no" for Norwegian companies (returns
            name, organisation number as "NO:<number>", legal form, status, registration date,
            NACE activity code, headcount; no account needed); "be" for Belgian companies (returns
            name, enterprise number as "BE:<number>", legal form, status, postcode, town; no account
            needed); "lu" for Luxembourg companies (returns name and RCS number as "LU:<number>";
            the first search downloads the latest yearly file, about 250 MB, once); "sk" for
            Slovak companies (returns name, IČO as "SK:<number>", status, registration date; no
            account needed).
    """
    with _tool_errors():
        if source == "sk":
            return [{**r, "ico": f"SK:{r['ico']}"} for r in RuzClient().search(name, limit=20)]
        if source == "lu":
            return [{**r, "number": f"LU:{r['number']}"} for r in StatecClient().search(name, limit=20)]
        if source == "be":
            return [{**r, "number": f"BE:{r['number']}"} for r in NbbClient().search(name, limit=20)]
        if source == "no":
            return [{**r, "number": f"NO:{r['number']}"} for r in BrregClient().search(name, limit=20)]
        if source == "gb":
            found = CompaniesHouseClient().search(name, limit=20)
            return [{**r, "number": f"GB:{r['number']}"} for r in found]
        if source == "ee":
            return [{**r, "code": f"EE:{r['code']}"} for r in AriregisterClient().search(name, limit=20)]
        if source == "lv":
            return [{**r, "regcode": f"LV:{r['regcode']}"} for r in UrClient().search(name, limit=20)]
        if source == "fi":
            return [
                {**r, "business_id": f"FI:{r['business_id']}"} for r in PrhClient().search(name, limit=20)
            ]
        if source == "dk":
            found = DanishCompanySearch().search(name, limit=20)
            return [{**r, "cvr": f"DK:{r['cvr']}"} for r in found]
        if source == "inpi":
            return FrenchCompanySearch().search(name, limit=20)
        return XbrlFilingsClient().search_entities(name, country=country)


def _identity(
    target: Company
    | FrenchCompany
    | DanishCompany
    | FinnishCompany
    | SlovakCompany
    | LatvianCompany
    | EstonianCompany
    | UKCompany
    | RomanianCompany
    | NorwegianCompany
    | BelgianCompany
    | LuxembourgCompany,
    fin: Financials,
) -> dict[str, str]:
    """Identifier and kind of accounts of a company, for tool results."""
    if isinstance(target, Company):
        return {"lei": target.lei, "accounts": "consolidated IFRS"}
    if isinstance(target, DanishCompany):
        return {"cvr": target.cvr, "accounts": fin.basis or fin.accounts}
    if isinstance(target, FinnishCompany):
        return {"business_id": target.business_id, "accounts": fin.basis or fin.accounts}
    if isinstance(target, SlovakCompany):
        return {"ico": target.ico, "accounts": fin.basis or fin.accounts}
    if isinstance(target, LatvianCompany):
        return {"registration_number": target.regcode, "accounts": fin.basis or fin.accounts}
    if isinstance(target, EstonianCompany):
        return {"registry_code": target.code, "accounts": fin.basis or fin.accounts}
    if isinstance(target, UKCompany):
        return {"company_number": target.number, "accounts": fin.basis or fin.accounts}
    if isinstance(target, RomanianCompany):
        return {"cui": target.cui, "accounts": fin.basis or fin.accounts}
    if isinstance(target, NorwegianCompany):
        return {"organisation_number": target.orgnr, "accounts": fin.basis or fin.accounts}
    if isinstance(target, BelgianCompany):
        return {"enterprise_number": target.number, "accounts": fin.basis or fin.accounts}
    if isinstance(target, LuxembourgCompany):
        return {"rcs_number": target.rcs, "accounts": fin.basis or fin.accounts}
    return {"siren": target.siren, "accounts": "French GAAP statutory accounts"}


def _is_dk_cash(target: object, statement: str, stmt: Statement) -> bool:
    """Danish accounts without a cash flow statement (small and medium-sized companies may omit it)."""
    return isinstance(target, DanishCompany) and statement == "cash_flow" and stmt.to_df().empty


def _span(years: int, start_year: int | None, end_year: int | None) -> int | None:
    """Number of years to ask for: all of the range when start_year is given, else 1 to 10."""
    return None if start_year is not None else max(1, min(years, 10))


@server.tool(annotations=LOOKUP)
def get_statement(
    company: str,
    statement: Literal["income", "balance", "cash_flow"] = "income",
    years: int = 3,
    start_year: int | None = None,
    end_year: int | None = None,
    source: Literal[
        "auto", "esef", "inpi", "dk", "fi", "sk", "lv", "ee", "gb", "ro", "no", "be", "lu"
    ] = "auto",
    consolidated: bool = False,
    full: bool = False,
) -> dict[str, Any]:
    """Get a normalised financial statement of a company over several fiscal years.

    Two sources: "esef" (EU-listed groups, consolidated IFRS accounts) and "inpi" (any French
    company, statutory French GAAP accounts of the legal entity, or with consolidated=True the
    group's consolidated accounts; no cash flow statement).

    Args:
        company: Company name (e.g. "Vinci"), stock ticker (e.g. "MC.PA"), 20-character LEI,
            9-digit SIREN, "DK:" and an 8-digit Danish CVR number (e.g. "DK:38635212"), or "FI:"
            and a Finnish Business ID (e.g. "FI:0681365-1"), or "SK:" and a Slovak IČO (e.g.
            "SK:00681300"), or "LV:" and a Latvian registration number (e.g. "LV:40003032949").
            A country prefix also takes a name ("LV:lidl", "EE:selver"), except "RO:". A name is
            looked up among listed companies, then in the national registries; if several
            companies match, the error lists them with the id to pass.
            US companies are not covered.
        statement: "income" (income statement), "balance" (balance sheet) or "cash_flow".
        years: Number of most recent fiscal years (1 to 10); ignored when start_year is given.
        start_year: First fiscal year wanted, e.g. 2021 (reports exist from fiscal 2020 at best).
        end_year: Last fiscal year wanted; defaults to the latest available.
        source: "auto" (a SIREN uses INPI, "DK:" / "FI:" / "SK:" / "LV:" / "EE:" / "GB:" / "RO:" /
            "NO:" / "BE:" / "LU:" and a number the national registry, anything else EU-listed
            companies), "esef", "inpi", "dk", "fi", "sk", "lv", "ee", "gb", "ro", "no", "be" or "lu".
        consolidated: the group's consolidated accounts instead of the company's own: French
            companies (SIREN, filed with INPI), Latvian, Estonian and UK ones. Listed companies are always
            consolidated; the Danish, Finnish and Slovak registries have no group accounts.
        full: Every line as the company presents it (its labels, order, subtotals and signs:
            expenses usually negative), each with its depth and XBRL concept, instead of the
            normalised items. Listed companies only; slower the first time (reads the report layout).
    """
    with _tool_errors():
        target = open_company(company, source=source)
        fin = load_financials(
            target,
            _span(years, start_year, end_year),
            start=start_year,
            end=end_year,
            consolidated=consolidated,
        )
        stmt: Statement = getattr(fin, _STATEMENT_METHODS[statement])(full=full)
        issues = fin.check()
    return {
        "company": target.name,
        **_identity(target, fin),
        "statement": statement,
        "currency": stmt.currencies,
        "units": (
            "full currency units; per share lines in currency per share, share counts in shares"
            if full
            else "full currency units; *_per_share / eps items in currency per share"
        ),
        "fiscal_years": [int(c) for c in stmt.to_df().columns],
        "items": _statement_payload(stmt),
        "source": (
            [f.viewer_url for f in fin.filings if f.viewer_url]
            if isinstance(target, Company)
            else [target.source_url]
        ),
        **(
            {"note": "no cash flow statement tagged: small and medium-sized Danish companies may omit it"}
            if _is_dk_cash(target, statement, stmt)
            else {"note": "the Finnish open data holds no cash flow statement"}
            if isinstance(target, FinnishCompany) and statement == "cash_flow" and stmt.to_df().empty
            else {"note": "Slovak statutory forms hold no cash flow statement"}
            if isinstance(target, SlovakCompany) and statement == "cash_flow" and stmt.to_df().empty
            else {"note": "no cash flow statement filed (small Latvian companies need not prepare one)"}
            if isinstance(target, LatvianCompany) and statement == "cash_flow" and stmt.to_df().empty
            else {"note": "the Estonian open data holds no cash flow statement"}
            if isinstance(target, EstonianCompany) and statement == "cash_flow" and stmt.to_df().empty
            else {"note": "no cash flow statement tagged (small UK companies need not prepare one)"}
            if isinstance(target, UKCompany) and statement == "cash_flow" and stmt.to_df().empty
            else {"note": "ANAF publishes no cash flow figures for Romanian companies"}
            if isinstance(target, RomanianCompany) and statement == "cash_flow" and stmt.to_df().empty
            else {"note": "the Norwegian register publishes no cash flow figures"}
            if isinstance(target, NorwegianCompany) and statement == "cash_flow" and stmt.to_df().empty
            else {"note": "Belgian annual accounts have no cash flow statement"}
            if isinstance(target, BelgianCompany) and statement == "cash_flow" and stmt.to_df().empty
            else {"note": "Luxembourg annual accounts have no cash flow statement"}
            if isinstance(target, LuxembourgCompany) and statement == "cash_flow" and stmt.to_df().empty
            else {}
        ),
        # Inconsistencies in the published data (values are returned as published, never corrected).
        "warnings": [str(i) for i in issues],
    }


@server.tool(annotations=LOOKUP)
def compare_companies(
    companies: list[str],
    metric: str = "revenue",
    years: int = 3,
    start_year: int | None = None,
    end_year: int | None = None,
    source: Literal[
        "auto", "esef", "inpi", "dk", "fi", "sk", "lv", "ee", "gb", "ro", "no", "be", "lu"
    ] = "auto",
    consolidated: bool = False,
    growth: bool = False,
) -> dict[str, Any]:
    """Compare one financial metric across several companies.

    Args:
        companies: Company names, tickers, LEIs or SIRENs (e.g. ["Vinci", "Inditex", "Stellantis"]).
        metric: Line item name such as "revenue", "net_income", "total_assets", or ratio name such
            as "operating_margin", "return_on_equity" (see list_line_items).
        years: Number of most recent fiscal years per company (1 to 10); ignored when start_year is given.
        start_year: First fiscal year wanted, e.g. 2021.
        end_year: Last fiscal year wanted; defaults to the latest available.
        source: "auto" (SIRENs use INPI), "esef" (listed companies) or "inpi" (French companies).
        consolidated: Use the group's consolidated accounts for French companies too (INPI), so
            that unlisted French groups compare with listed ones.
        growth: Also return the change from start_year (or the first year every company reports) to
            the last year, as an amount and as a fraction (0.32 is +32%). Null means no figure for one of
            the two years, or no percentage because the starting figure is zero or negative.
    """
    with _tool_errors():
        ratio = next((r for r in RATIOS if r.name == metric), None)
        if ratio is not None:
            name, label, per_share = ratio.name, ratio.label, False
        else:
            name, label, _, per_share = metric_info(metric)
        span = _span(years, start_year, end_year)
        table = compare(
            companies,
            name,
            years=span,
            start=start_year,
            end=end_year,
            source=source,
            consolidated=consolidated,
        )
        grown = _growth(table, start=start_year, end=end_year) if growth else None
    return {
        "metric": name,
        "label": label,
        "per_share": per_share,
        **(
            {
                "growth": {
                    str(company): {
                        "start_year": int(row["start_year"]),
                        "end_year": int(row["end_year"]),
                        "change": _num(row["change"]),
                        "change_pct": _num(row["change_pct"]),
                    }
                    for company, row in grown.iterrows()
                }
            }
            if grown is not None
            else {}
        ),
        **({"ratio_unit": ratio.unit, "formula": ratio.formula} if ratio is not None else {}),
        "values": {
            # Only years with a reported value: other years are outside the company's window or unreported.
            str(company): {str(year): _num(v) for year, v in row.dropna().items()}
            for company, row in table.iterrows()
        },
        "accounts": table.attrs.get("accounts", {}),
        "warnings": [
            *([w] if (w := mixed_accounts_warning(table.attrs.get("accounts", {}))) else []),
            *table.attrs.get("warnings", []),
        ],
    }


@server.tool(annotations=LOOKUP)
def get_ratios(
    company: str,
    years: int = 3,
    start_year: int | None = None,
    end_year: int | None = None,
    source: Literal[
        "auto", "esef", "inpi", "dk", "fi", "sk", "lv", "ee", "gb", "ro", "no", "be", "lu"
    ] = "auto",
    consolidated: bool = False,
) -> dict[str, Any]:
    """Get financial ratios of a company (margins, returns, financial structure, cash flow).

    Every ratio is a fixed formula over the normalised statements, returned with it. A null
    value means an input is not reported for that year: never estimate it. "percent" ratios
    are fractions (0.123 = 12.3 %), "times" ratios are multiples, "amount" ratios are in full
    currency units.

    Args:
        company: Company name, ticker, LEI, SIREN or national number such as DK:, LV: (see get_statement).
        years: Number of most recent fiscal years (1 to 10); ignored when start_year is given.
        start_year: First fiscal year wanted, e.g. 2021.
        end_year: Last fiscal year wanted; defaults to the latest available.
        source: "auto" (a SIREN uses INPI, "DK:" / "FI:" / "SK:" / "LV:" / "EE:" / "GB:" / "RO:" /
            "NO:" / "BE:" / "LU:" and a number the national registry, anything else EU-listed
            companies), "esef", "inpi", "dk", "fi", "sk", "lv", "ee", "gb", "ro", "no", "be" or "lu".
        consolidated: the group's consolidated accounts instead of the company's own: French
            companies (SIREN, filed with INPI), Latvian, Estonian and UK ones. Listed companies are always
            consolidated; the Danish, Finnish and Slovak registries have no group accounts.
    """
    with _tool_errors():
        target = open_company(company, source=source)
        fin = load_financials(
            target,
            _span(years, start_year, end_year),
            start=start_year,
            end=end_year,
            consolidated=consolidated,
        )
        result = fin.ratios()
    table = result.to_df()
    info = result.formulas.to_dict("records")
    return {
        "company": target.name,
        "accounts": fin.basis or fin.accounts,
        "currency": result.currencies,
        "fiscal_years": [int(c) for c in table.columns],
        "ratios": [
            {
                "ratio": str(r["ratio"]),
                "label": str(r["label"]),
                "unit": str(r["unit"]),
                "formula": str(r["formula"]),
                "values": {str(y): _num(v) for y, v in table.loc[str(r["ratio"])].items()},
            }
            for r in info
        ],
        "warnings": _outages(target),
    }


@server.tool(annotations=LOOKUP)
def get_history(
    company: str,
    metric: str = "revenue",
    start_year: int | None = None,
    end_year: int | None = None,
    source: Literal[
        "auto", "esef", "inpi", "dk", "fi", "sk", "lv", "ee", "gb", "ro", "no", "be", "lu"
    ] = "auto",
    consolidated: bool = False,
) -> dict[str, Any]:
    """Get the long history of one line item, over every annual report available.

    Use this for trends over many years (get_statement returns 3 years by default). Each
    year's value comes from that year's own report, as reported; null means no report for that
    year or the item is not reported: never interpolate it.

    Args:
        company: Company name, ticker, LEI, SIREN or national number such as DK:, LV: (see get_statement).
        metric: Line item name, e.g. "revenue", "net_income", "total_assets" (see list_line_items;
            ratios are not supported here, use get_ratios).
        start_year: First fiscal year wanted; defaults to the oldest report (ESEF reports exist
            from fiscal 2020 at best, INPI accounts from 2017).
        end_year: Last fiscal year wanted; defaults to the latest report.
        source: "auto" (a SIREN uses INPI, "DK:" / "FI:" / "SK:" / "LV:" / "EE:" / "GB:" / "RO:" /
            "NO:" / "BE:" / "LU:" and a number the national registry, anything else EU-listed
            companies), "esef", "inpi", "dk", "fi", "sk", "lv", "ee", "gb", "ro", "no", "be" or "lu".
        consolidated: the group's consolidated accounts instead of the company's own: French
            companies (SIREN, filed with INPI), Latvian, Estonian and UK ones. Listed companies are always
            consolidated; the Danish, Finnish and Slovak registries have no group accounts.
    """
    with _tool_errors():
        _check_history_args(metric, start_year, end_year)
        name, label, _, per_share = metric_info(metric)
        target = open_company(company, source=source)
        frame = load_facts(target, name, start=start_year, end=end_year, consolidated=consolidated)
    return {
        "company": target.name,
        "metric": name,
        "label": label,
        "per_share": per_share,
        "accounts": frame.attrs["accounts"],
        "values": {str(year): _num(v) for year, v in frame["value"].items()},
        "provenance": [
            {
                "fiscal_year": int(year),  # type: ignore[call-overload]
                "value": _num(row["value"]),
                "unit": row["unit"],
                "concept": row["concept"],
                "period_start": None if row["period_start"] is None else str(row["period_start"]),
                "period_end": None if row["period_end"] is None else str(row["period_end"]),
                "filing_id": row["filing_id"],
            }
            for year, row in frame.iterrows()
        ],
        "warnings": _outages(target),
    }


def _listed(company: str) -> Company:
    target = open_company(company, source="auto", listed_only=True)
    if not isinstance(target, Company):
        raise ValueError(
            f"{target.name}: report text and company details come from ESEF annual reports, which only "
            "listed companies publish; for a listed company give its name, ticker or LEI."
        )
    return target


@server.tool(annotations=LOOKUP)
def get_report_notes(
    company: str,
    topic: str | None = None,
    year: int | None = None,
    search_text: bool = False,
    max_chars: int = 20_000,
) -> dict[str, Any]:
    """Read the notes to the accounts of a listed company's annual report (ESEF), as plain text.

    Without topic: the list of notes (title, concept, length). With a topic such as "income tax",
    "goodwill", "segments", "leases" or "risk": the text of the best-matching note, and the
    titles of the other matches. Tables are flattened to lines with cells separated by "|".
    The text is in the report's language (often not English).

    Args:
        company: Company name, ticker or LEI of a listed company, e.g. "Vinci" or "ASML".
        topic: Words of the note's title; omit to list the notes.
        year: Fiscal year; defaults to the latest annual report. ESEF tags notes since 2022.
        search_text: Match the topic against the notes' text instead of their titles; returns
            the matching titles only.
        max_chars: Longest text returned; longer notes are cut and flagged "truncated".
    """
    with _tool_errors():
        notes = _listed(company).notes(year)
        result: dict[str, Any] = {
            "company": notes.company,
            "fiscal_year": notes.fiscal_year,
            "language": next((n.language for n in notes if n.language), None),
        }
        if topic is None or search_text:
            listed = notes.search(topic, in_text=True) if topic else notes
            result["notes"] = [
                {"title": n.title, "concept": n.concept, "characters": len(n.text)} for n in listed
            ]
            return result
        matches = notes.search(topic)
        if not len(matches):
            raise ValueError(
                f"No note title matches {topic!r}; call without topic to list them, or set search_text=true."
            )
        note = matches[0]
        text = note.text
        result.update(
            {
                "title": note.title,
                "concept": note.concept,
                "text": text[:max_chars],
                "truncated": len(text) > max_chars,
                "characters": len(text),
                "other_matches": [n.title for n in list(matches)[1:10]],
            }
        )
        return result


@server.tool(annotations=LOOKUP)
def query_facts(
    company: str,
    search: str | None = None,
    year: int | None = None,
    breakdowns: bool | None = None,
    comparatives: bool = False,
    limit: int = 100,
    source: Literal["auto", "esef", "dk", "fi", "gb"] = "auto",
    consolidated: bool = False,
) -> dict[str, Any]:
    """Every figure an XBRL report tags, filtered by concept name: what the statements leave out.

    Use this when a figure is not a standard line item (see list_line_items): company-specific
    extension concepts, segment or geographic breakdowns, details of a note. Values are as
    reported, in full units, with their concept, unit, period and dimensions. Works for listed
    companies (ESEF), Danish (DK:), Finnish (FI:) and UK (GB:) companies.

    Args:
        company: Company name, ticker, LEI, or DK: / FI: / GB: and a company number.
        search: Words that must all appear in the concept name, e.g. "revenue", "lease
            liabilities", "employees"; every fact when omitted.
        year: Fiscal year of the report; the latest by default.
        breakdowns: true for dimensional facts only (segments, equity components...), false for
            totals only, null for both.
        comparatives: also return the earlier years the report restates.
        limit: Maximum number of facts returned (the total count is always given).
        source: "auto", "esef", "dk", "fi" or "gb" (see get_statement).
        consolidated: group accounts where the registry has them separately (UK group accounts;
            listed companies are always consolidated).
    """
    with _tool_errors():
        target = open_company(company, source=source)
        report = load_report(target, year, consolidated=consolidated)
        frame = report.query(search, dimensional=breakdowns, own_year=not comparatives)
    return {
        "company": target.name,
        "report": report.id,
        "fiscal_year": report.fiscal_year,
        "count": len(frame),
        "facts": [
            {
                **row,
                "value": _num(row["value"]) if isinstance(row["value"], float) else row["value"],
                "period_start": row["period_start"].isoformat() if row["period_start"] is not None else None,
                "period_end": row["period_end"].isoformat(),
            }
            for row in frame.head(max(limit, 0)).to_dict(orient="records")
        ],
    }


@server.tool(annotations=LOOKUP)
def get_company_info(company: str) -> dict[str, str]:
    """What a listed company's latest annual report says about it.

    Returns name, LEI, country and, when the report tags them: legal_form, registered_office,
    domicile, country_of_incorporation, principal_place_of_business, activities, parent,
    ultimate_parent, and the link to read the report.

    Args:
        company: Company name, ticker or LEI of a listed company.
    """
    with _tool_errors():
        return _listed(company).info()


@server.tool(annotations=LOOKUP)
def latest_filings(
    country: str | None = None, year: int | None = None, limit: int = 30
) -> list[dict[str, Any]]:
    """The reports most recently added to filings.xbrl.org (EU-listed companies), newest first.

    Annual and interim reports alike. Use a result's "lei" as the company of get_statement.

    Args:
        country: ISO country code, e.g. "FR"; every country by default.
        year: Fiscal year of the reports.
        limit: Maximum number of reports (at most 500).
    """
    with _tool_errors():
        frame = _latest_filings(country, year=year, limit=min(limit, 500))
    return [
        {
            **{str(k): v for k, v in row.items() if k not in ("period_end", "added")},
            "period_end": row["period_end"].isoformat(),
            "added": row["added"].isoformat() if row["added"] else None,
        }
        for row in frame.to_dict(orient="records")
    ]


@server.tool(annotations=LOOKUP)
def find_company(name: str, sources: list[str] | None = None, limit: int = 5) -> dict[str, Any]:
    """Find a company by name in every source at once: listed companies and national registries.

    Use it first when you do not know where a company is listed or registered. Each match has
    the "id" to pass to the other tools: an LEI (listed), a SIREN (France), or a national number
    with its prefix ("FI:0114296-7", "LV:40003032949", "EE:10238429", "DK:...").

    Args:
        name: Part of the company name (e.g. "tallink").
        sources: Optional subset of "listed", "FR", "GB", "DK", "FI", "LV", "EE", "NO", "BE", "LU", "SK".
        limit: Matches per source (at most 20).
    """
    with _tool_errors():
        frame = _find_company(name, sources=sources, limit=min(limit, 20))
    return {"matches": frame.to_dict(orient="records"), "failed_sources": frame.attrs.get("errors", {})}


@server.tool(annotations=LOOKUP)
def screen_companies(
    country: Literal["EE", "LV", "RO"],
    metric: str = "revenue",
    year: int | None = None,
    top: int = 25,
    consolidated: bool = False,
    ascending: bool = False,
    min_revenue: float | None = None,
    sector: str | None = None,
    since: int | None = None,
) -> list[dict[str, Any]]:
    """Rank every company of a country, listed or not, by one figure or ratio of one fiscal year.

    For "the largest companies in Estonia by revenue", "the biggest loss makers in Latvia in
    2024" and the like. Every company files its accounts as open data in these countries. Use a
    result's "id" (e.g. "EE:10238429") as the company of get_statement.

    Args:
        country: "EE" (Estonia), "LV" (Latvia) or "RO" (Romania: company accounts only; the first
            ranking of a year downloads about 90 MB, about a minute).
        metric: A line item, e.g. "revenue", "net_income", "total_assets", "total_equity", or a
            ratio, e.g. "net_margin", "return_on_equity", "equity_ratio" (list_line_items with
            source "ee", "lv" or "ro" lists them). Percentage ratios are fractions (0.12 = 12%).
        year: Fiscal year; by default the latest one most companies have filed for.
        top: Number of companies (at most 500).
        consolidated: Rank groups by their consolidated figures instead of companies.
        ascending: Smallest values first (largest losses for net_income).
        min_revenue: Only companies with at least this revenue (in the country's currency: euros,
            lei for RO); use it with ratios, which tiny companies dominate otherwise (e.g. 10000000).
        sector: Romania only: activity code prefix (NACE / CAEN digits), e.g. "29" motor
            vehicles, "47" retail trade, "6201" software development.
        since: Rank by growth in % from this fiscal year to `year` ("the fastest-growing companies
            in Estonia since 2019"), line items only. Adds start_year, start_value, change and
            change_pct (0.32 = +32%). min_revenue then applies to both years and is 1000000 unless
            given. Not adjusted for inflation; growth can come from a merger.
    """
    with _tool_errors():
        frame = _screen(
            country,
            metric,
            year=year,
            top=min(top, 500),
            consolidated=consolidated,
            ascending=ascending,
            min_revenue=min_revenue,
            sector=sector,
            since=since,
        )
    return [
        {
            **{str(k): v for k, v in row.items() if k != "period_end"},
            "period_end": row["period_end"].isoformat(),
        }
        for row in frame.to_dict(orient="records")
    ]


@server.tool(annotations=LOOKUP)
def list_line_items(
    source: Literal["esef", "inpi", "dk", "fi", "sk", "lv", "ee", "gb", "ro", "no", "be", "lu"] = "esef",
) -> list[dict[str, Any]]:
    """List every available metric (line item or ratio) with its statement and where it comes from.

    Args:
        source: "esef" (IFRS concepts of listed companies) or "inpi" (cerfa lines of French
            statutory accounts, for complete "C" and simplified "S" accounts) or "dk" (Danish
            GAAP concepts of Danish statutory accounts) or "fi" (SBR codes of Finnish statutory
            accounts) or "sk" (rows of the Slovak statutory forms) or "lv" (columns of the
            Latvian annual report open data) or "ee" (elements of the Estonian open data) or
            "gb" (FRS 102 concepts of UK accounts) or "ro" (ANAF indicators of Romanian accounts)
            or "no" (figures of the Norwegian Register of Company Accounts), "be" (heading codes
            of the Belgian standard format) or "lu" (STATEC line identifiers of the eCDF forms).
    """
    if source == "lu":
        return [
            {"item": i.name, "label": i.label, "statement": i.statement, "line": i.layouts["lu"][0].code}
            for i in LU_LINE_ITEMS
        ]
    if source == "be":
        return [
            {"item": i.name, "label": i.label, "statement": i.statement, "code": i.layouts["be"][0].code}
            for i in BE_LINE_ITEMS
        ]
    if source == "no":
        return [
            {"item": i.name, "label": i.label, "statement": i.statement, "path": i.layouts["no"][0].code}
            for i in NO_LINE_ITEMS
        ] + [
            {"item": r.name, "label": r.label, "statement": "ratio", "formula": r.formula, "unit": r.unit}
            for r in RATIOS
            if "statutory" in r.accounts
        ]
    if source == "gb":
        british: list[dict[str, Any]] = [
            {"item": i.name, "label": i.label, "statement": i.statement, "concepts": list(i.concepts)}
            for i in UK_LINE_ITEMS
        ]
        return british + [
            {"item": r.name, "label": r.label, "statement": "ratio", "formula": r.formula, "unit": r.unit}
            for r in RATIOS
            if "statutory" in r.accounts
        ]
    if source == "ro":
        return [
            {
                "item": i.name,
                "label": i.label,
                "statement": i.statement,
                "indicators": [x.code for x in i.layouts["ro"]],
            }
            for i in RO_LINE_ITEMS
        ] + [
            {"item": r.name, "label": r.label, "statement": "ratio", "formula": r.formula, "unit": r.unit}
            for r in RATIOS
            if "statutory" in r.accounts
        ]
    if source == "ee":
        estonian: list[dict[str, Any]] = [
            {
                "item": i.name,
                "label": i.label,
                "statement": i.statement,
                "elements": [x.code for x in i.layouts["ee"]],
            }
            for i in EE_LINE_ITEMS
        ]
        return estonian + [
            {"item": r.name, "label": r.label, "statement": "ratio", "formula": r.formula, "unit": r.unit}
            for r in RATIOS
            if "statutory" in r.accounts
        ]
    if source == "lv":
        latvian: list[dict[str, Any]] = [
            {
                "item": i.name,
                "label": i.label,
                "statement": i.statement,
                "columns": [x.code for x in i.layouts["lv"]],
            }
            for i in LV_LINE_ITEMS
        ]
        return latvian + [
            {"item": r.name, "label": r.label, "statement": "ratio", "formula": r.formula, "unit": r.unit}
            for r in RATIOS
            if "statutory" in r.accounts
        ]
    if source == "sk":
        slovak: list[dict[str, Any]] = [
            {
                "item": i.name,
                "label": i.label,
                "statement": i.statement,
                # table (A assets, P equity and liabilities, V income statement) and row number
                "form_rows": {
                    {"699": "standard", "687": "micro"}[t]: [
                        f"{'APV'[x.page - 1]}{int(x.code):03d}" for x in lines
                    ]
                    for t, lines in i.layouts.items()
                },
            }
            for i in SK_LINE_ITEMS
        ]
        return slovak + [
            {"item": r.name, "label": r.label, "statement": "ratio", "formula": r.formula, "unit": r.unit}
            for r in RATIOS
            if "statutory" in r.accounts
        ]
    if source == "fi":
        finnish: list[dict[str, Any]] = [
            {"item": i.name, "label": i.label, "statement": i.statement, "sbr_codes": list(i.concepts)}
            for i in FI_LINE_ITEMS
        ]
        return finnish + [
            {"item": r.name, "label": r.label, "statement": "ratio", "formula": r.formula, "unit": r.unit}
            for r in RATIOS
            if "statutory" in r.accounts
        ]
    if source == "dk":
        danish: list[dict[str, Any]] = [
            {"item": i.name, "label": i.label, "statement": i.statement, "fsa_concepts": list(i.concepts)}
            for i in DK_LINE_ITEMS
        ]
        return danish + [
            {"item": r.name, "label": r.label, "statement": "ratio", "formula": r.formula, "unit": r.unit}
            for r in RATIOS
            if "statutory" in r.accounts
        ]
    if source == "inpi":
        french: list[dict[str, Any]] = [
            {
                "item": i.name,
                "label": i.label,
                "statement": i.statement,
                # C complete, S simplified, K consolidated (consolidated=True)
                "cerfa_lines": {kind: cerfa_formula(lines, prefix="") for kind, lines in i.layouts.items()},
            }
            for i in french_items_all()
        ]
        french += [
            {"item": r.name, "label": r.label, "statement": "ratio", "formula": r.formula, "unit": r.unit}
            for r in RATIOS
            if "statutory" in r.accounts
        ]
        return french
    items: list[dict[str, Any]] = [
        {"item": i.name, "label": i.label, "statement": i.statement, "ifrs_concepts": list(i.concepts)}
        for i in LINE_ITEMS
    ]
    # Ratios can be compared like line items (compare_companies) or listed with get_ratios.
    items += [
        {"item": r.name, "label": r.label, "statement": "ratio", "formula": r.formula, "unit": r.unit}
        for r in RATIOS
        if "consolidated" in r.accounts
    ]
    return items


@server.tool(annotations=LOOKUP)
def list_countries() -> list[dict[str, Any]]:
    """List the countries covered, by ISO 3166-1 alpha-2 code, and how to name a company of each.

    "listed" says whether the country's listed groups are covered (source "esef", by name with
    country=CODE); "registry_number" and "registry_example" say how to write a registry number
    to read any company of the country (e.g. "DK:54562519"); "note" says why the country's
    other companies are not covered, when they are not.
    """
    from eurofin.countries import COUNTRIES

    return [
        {
            "code": c.code,
            "country": c.name,
            "listed": c.listed,
            "registry": c.registry,
            "registry_number": c.number,
            "registry_example": c.example,
            "note": c.note,
        }
        for c in COUNTRIES
    ]


def run() -> None:
    """Run the server over stdio (logs on stderr)."""
    logging.basicConfig(level=logging.WARNING, stream=sys.stderr)
    server.run("stdio")
