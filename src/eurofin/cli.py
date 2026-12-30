"""Command-line interface: ``eurofin show``, ``eurofin compare``, ``eurofin mcp``..."""

from __future__ import annotations

import io
import locale
import logging
import math
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from enum import Enum
from pathlib import Path
from typing import Annotated, Any

import httpx
import pandas as pd
import typer
from rich.console import Console
from rich.logging import RichHandler
from rich.table import Table
from rich.text import Text

from eurofin import __version__
from eurofin._display import pick_scale
from eurofin._growth import growth, signed
from eurofin.belgian import BelgianCompany
from eurofin.charts import FORMATS as CHART_FORMATS
from eurofin.charts import chart
from eurofin.checks import Issue
from eurofin.company import Company, _check_history_args, compare, load_facts, load_financials, load_report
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
from eurofin.countries import Country, normalise_country
from eurofin.countries import country as country_info
from eurofin.danish import DanishCompany
from eurofin.estonian import EstonianCompany
from eurofin.exceptions import EurofinError, SourceUnavailable
from eurofin.find import find_company
from eurofin.finnish import FinnishCompany
from eurofin.french import FrenchCompany, mixed_accounts_warning, open_company
from eurofin.latest import latest_filings
from eurofin.latvian import LatvianCompany
from eurofin.luxembourg import LuxembourgCompany
from eurofin.norwegian import NorwegianCompany
from eurofin.ratios import RATIOS, Ratios, format_ratio
from eurofin.romanian import RomanianCompany
from eurofin.screener import GROWTH_MIN_REVENUE, screen
from eurofin.slovak import SlovakCompany
from eurofin.sources.ariregister import AriregisterClient
from eurofin.sources.brreg import BrregClient
from eurofin.sources.companies_house import CompaniesHouseClient
from eurofin.sources.cvr_search import ACCESS_HELP, DanishCompanySearch
from eurofin.sources.nbb import NbbClient
from eurofin.sources.prh import PrhClient
from eurofin.sources.recherche_entreprises import FrenchCompanySearch
from eurofin.sources.ruz import RuzClient
from eurofin.sources.statec import StatecClient
from eurofin.sources.tickers import TickerLookup, on_exchange, split_ticker
from eurofin.sources.ur import UrClient
from eurofin.sources.xbrl_filings import XbrlFilingsClient
from eurofin.statements import Statement, copy_to_clipboard, scale_to_millions, table_to_csv
from eurofin.uk import UKCompany

app = typer.Typer(
    name="eurofin",
    help="European company financial statements from official ESEF (XBRL) annual reports.",
    no_args_is_help=True,
    add_completion=False,
)
out = Console()
err = Console(stderr=True)


def _country_code(value: str | None) -> str | None:
    """--country: an ISO 3166-1 alpha-2 code (UK and EL accepted), checked before any search."""
    if value is None:
        return None
    try:
        return normalise_country(value)
    except ValueError as exc:
        found = country_info(value)
        hint = f" ({found.name} is {found.code})" if found else ""
        raise typer.BadParameter(f"{exc}{hint}") from exc


class StatementChoice(str, Enum):
    income = "income"
    balance = "balance"
    cash_flow = "cash-flow"
    all = "all"


def _version(value: bool) -> None:
    if value:
        out.print(f"eurofin {__version__}")
        raise typer.Exit()


@app.callback()
def main(
    verbose: Annotated[bool, typer.Option("--verbose", "-v", help="Show progress logs.")] = False,
    version: Annotated[
        bool, typer.Option("--version", callback=_version, is_eager=True, help="Show the version and exit.")
    ] = False,
) -> None:
    """European company financial statements from official ESEF (XBRL) annual reports."""
    for stream in (sys.stdout, sys.stderr):
        # A console or pipe in a legacy code page must not crash on a character it lacks.
        if isinstance(stream, io.TextIOWrapper) and (stream.encoding or "").lower() not in ("utf-8", "utf8"):
            stream.reconfigure(errors="replace")
    logging.basicConfig(
        level=logging.WARNING,
        format="%(message)s",
        handlers=[RichHandler(console=err, show_path=False)],
    )
    # --verbose shows eurofin's own progress, not the HTTP library's request logs.
    logging.getLogger("eurofin").setLevel(logging.INFO if verbose else logging.WARNING)


@contextmanager
def _friendly_errors() -> Iterator[None]:
    """Turn library and network errors into a clear message and a non-zero exit code."""
    try:
        yield
    except SourceUnavailable as exc:
        err.print(f"[bold red]Network error:[/] {exc}", highlight=False)
        raise typer.Exit(2) from exc
    except (EurofinError, ValueError) as exc:
        err.print(f"[bold red]Error:[/] {exc}", highlight=False)
        raise typer.Exit(1) from exc
    except httpx.HTTPError as exc:
        err.print(
            f"[bold red]Network error:[/] could not reach filings.xbrl.org ({type(exc).__name__}). "
            "Check your connection and try again.",
            highlight=False,
        )
        raise typer.Exit(2) from exc


def _save_chart(frame: pd.DataFrame, output: Path, title: str | None) -> None:
    """Save a chart of the table; a missing matplotlib or an impossible chart is a clear error."""
    try:
        chart(frame, output, title=title)
    except ImportError as exc:
        raise ValueError(str(exc)) from exc


def _fmt(value: float, per_share: bool, divisor: float = 1e6) -> str:
    if math.isnan(value):
        return "—"
    if per_share:  # per share amounts; share counts (same rows in full statements) need no decimals
        text = f"{value:,.2f}" if abs(value) < 1e4 else f"{value:,.0f}"
    else:
        text = f"{value / divisor:,.0f}"
    return "0" if text.lstrip("-").strip("0.,") == "" else text  # no "-0" for tiny amounts


_scale = pick_scale


def _render(
    title: str,
    frame: pd.DataFrame,
    per_share_rows: set[str],
    first_column: str,
    divisor: float = 1e6,
    outline: pd.DataFrame | None = None,
    extra: pd.DataFrame | None = None,
) -> Table:
    table = Table(title=title, title_justify="left", header_style="bold")
    table.add_column(first_column)
    for col in frame.columns:
        table.add_column(str(col), justify="right")
    for col in extra.columns if extra is not None else ():
        table.add_column(str(col), justify="right", style="bold")
    depth = dict(zip(outline["item"], outline["depth"], strict=True)) if outline is not None else {}
    headings = set(outline.loc[outline["abstract"], "item"]) if outline is not None else set()
    for position, (label, row) in enumerate(frame.iterrows()):
        name = str(label)
        values = [_fmt(float(v), name in per_share_rows, divisor) for v in row]
        values += [] if extra is None else [str(v) for v in extra.iloc[position]]
        shown = "  " * int(depth.get(name, 0)) + name
        if name in headings:  # a heading of a full statement: no values
            table.add_row(Text(shown, style="bold"))
        else:
            table.add_row(shown, *values)
    return table


def _statement_table(stmt: Statement) -> Table:
    per_share = stmt.per_share_items()
    currency = "/".join(stmt.currencies) or "?"
    names = {"income": "Income statement", "balance": "Balance sheet", "cash_flow": "Cash flow"}
    divisor, unit = _scale(stmt.to_df(), per_share)
    note = f"{currency} {unit}".strip() + (
        f", per share in {currency}" if per_share & set(stmt.to_df().index) else ""
    )
    title = f"{stmt.company} — {names[stmt.kind]}{' (full)' if stmt.outline is not None else ''} ({note})"
    return _render(title, stmt.to_df(), per_share, "item", divisor, stmt.outline)


class SourceChoice(str, Enum):
    auto = "auto"
    esef = "esef"
    inpi = "inpi"
    dk = "dk"
    fi = "fi"
    sk = "sk"
    lv = "lv"
    ee = "ee"
    gb = "gb"
    ro = "ro"
    no = "no"
    be = "be"
    lu = "lu"


SourceOpt = Annotated[
    SourceChoice,
    typer.Option(
        "--source",
        help="esef: listed companies (IFRS, by name or LEI); inpi: French companies (statutory "
        "accounts, by SIREN or name; needs INPI_USERNAME/INPI_PASSWORD); dk: Danish companies "
        "(by CVR number); fi: Finnish companies (statutory accounts, by Business ID); sk: Slovak "
        "companies (statutory accounts, by IČO); lv: Latvian companies (company or group accounts, "
        "by registration number or name); ee: Estonian companies (key figures, company or group, by "
        "registry code or name); gb: UK companies (Companies House accounts, by company number or name; "
        "needs CH_API_KEY); ro: Romanian companies (ANAF key figures, by CUI); no: Norwegian companies "
        "(company or group accounts, by organisation number or name); be: Belgian companies (National "
        "Bank of Belgium, by enterprise number or name); lu: Luxembourg companies (STATEC open data, by "
        "RCS number or name; downloads yearly files once); auto: inpi for a SIREN, dk for DK:<CVR>, fi for "
        "FI:<Business ID>, sk for SK:<IČO>, lv for LV:<registration number>, ee for EE:<registry code>, "
        "gb for GB:<company number>, ro for RO:<CUI>, no for NO:<org. number>, be for BE:<number>, lu for "
        "LU:<RCS number>.",
    ),
]


class DecimalChoice(str, Enum):
    auto = "auto"
    dot = "."
    comma = ","


# Options shared by several commands.
YearsOpt = Annotated[
    int | None, typer.Option("--years", "-y", min=1, help="Number of most recent fiscal years [default: 3].")
]
FromOpt = Annotated[int | None, typer.Option("--from", help="First fiscal year, e.g. 2021.")]
ToOpt = Annotated[int | None, typer.Option("--to", help="Last fiscal year, e.g. 2024.")]
ConsolidatedOpt = Annotated[
    bool,
    typer.Option(
        "--consolidated",
        help="French (INPI), Latvian, Estonian and UK companies: the group's accounts, not the company's.",
    ),
]
GrowthOpt = Annotated[
    bool,
    typer.Option(
        "--growth",
        help="Add the change since the first year, as an amount and in %. Choose that year with --from.",
    ),
]
TitleOpt = Annotated[str | None, typer.Option("--title", help="Title of the chart (.png, .svg, .pdf).")]
CopyOpt = Annotated[
    bool, typer.Option("--copy", help="Copy the table to the clipboard, ready to paste into a spreadsheet.")
]
MillionsOpt = Annotated[
    bool, typer.Option("--millions", help="Export and copy amounts in millions (per-share items unchanged).")
]
DecimalOpt = Annotated[
    DecimalChoice,
    typer.Option(
        "--decimal",
        help="Decimal mark for --copy and .csv files; 'auto' follows your system settings "
        "(',' with ';' columns for French, German... spreadsheets).",
    ),
]


def _decimal_mark(choice: DecimalChoice) -> str:
    """The decimal mark the user's spreadsheet expects."""
    if choice is not DecimalChoice.auto:
        return str(choice.value)
    try:
        saved = locale.setlocale(locale.LC_NUMERIC)
        locale.setlocale(locale.LC_NUMERIC, "")
        mark = str(locale.localeconv()["decimal_point"])
        locale.setlocale(locale.LC_NUMERIC, saved)
    except locale.Error:
        return "."
    return "," if mark == "," else "."


def _ratios_table(ratios: Ratios) -> Table:
    frame = ratios.to_df()
    units = dict(zip(ratios.formulas["ratio"], ratios.formulas["unit"], strict=True))
    formulas = dict(zip(ratios.formulas["ratio"], ratios.formulas["formula"], strict=True))
    amounts = frame.loc[[r for r in frame.index if units[str(r)] == "amount"]]
    divisor, unit = _scale(amounts, set())
    currency = "/".join(ratios.currencies) or "?"
    note = f" (amounts in {currency} {unit})".replace(" )", ")") if len(amounts) else ""
    title = f"{ratios.company} — Ratios{note}"
    table = Table(title=title, title_justify="left", header_style="bold")
    table.add_column("ratio")
    for col in frame.columns:
        table.add_column(str(col), justify="right")
    table.add_column("formula", style="dim")
    for name, row in frame.iterrows():
        cells = [format_ratio(float(v), units[str(name)], divisor) for v in row]
        table.add_row(str(name), *cells, formulas[str(name)])
    return table


def _render_ratio(title: str, frame: pd.DataFrame, unit: str, extra: pd.DataFrame | None = None) -> Table:
    # A narrow table would wrap the formula in the title: make the table at least as wide.
    table = Table(title=title, title_justify="left", header_style="bold", min_width=len(title))
    table.add_column("company")
    for col in frame.columns:
        table.add_column(str(col), justify="right")
    for col in extra.columns if extra is not None else ():
        table.add_column(str(col), justify="right", style="bold")
    for position, (name, row) in enumerate(frame.iterrows()):
        more = [] if extra is None else [str(v) for v in extra.iloc[position]]
        table.add_row(str(name), *(format_ratio(float(v), unit) for v in row), *more)
    return table


def _write(path: Path, stmt: Statement, *, millions: bool, decimal: str) -> None:
    suffix = path.suffix.lower()
    if suffix == ".csv":
        stmt.to_csv(path, millions=millions, decimal=decimal)
    elif suffix == ".xlsx":
        stmt.to_excel(path, millions=millions)
    elif suffix == ".json":
        stmt.to_json(path)  # always full units: JSON is for programs
    else:
        raise ValueError(f"Unsupported output format {suffix!r}: use .csv, .xlsx or .json.")


def _copy_statements(stmts: list[Statement], *, millions: bool, decimal: str) -> None:
    blocks = []
    for stmt in stmts:
        unit = "/".join(stmt.currencies) or "?"
        title = f"{stmt.company} — {stmt.kind} ({unit}{' millions' if millions else ''})"
        text = table_to_csv(
            stmt.to_df(millions=millions), None, index_label="item", decimal=decimal, sep="\t"
        )
        blocks.append(f"{title}\n{text}" if len(stmts) > 1 else text or "")
    copy_to_clipboard("\n".join(b or "" for b in blocks))
    err.print("Copied to the clipboard: paste it into your spreadsheet (Ctrl+V).")


@app.command()
def search(
    name: Annotated[str, typer.Argument(help="Part of the company name (case-insensitive).")],
    country: Annotated[
        str | None,
        typer.Option(
            "--country",
            "-c",
            help="ISO country code, e.g. FR (see `eurofin countries`).",
            callback=_country_code,
        ),
    ] = None,
    source: SourceOpt = SourceChoice.esef,
) -> None:
    """Find companies by name or ticker: LEI, SIREN, CVR, Business ID, LV or EE number."""
    table = Table(header_style="bold")
    if source is SourceChoice.gb:
        with _friendly_errors(), err.status("Searching Companies House…"):
            british = CompaniesHouseClient().search(name, limit=20)
        if not british:
            err.print(f"No UK company matches {name!r}.")
            raise typer.Exit(1)
        for column in ("Company", "Company number", "Status", "Type", "Incorporated"):
            table.add_column(column)
        for r in british:
            table.add_row(r["name"], f"GB:{r['number']}", r["status"], r["type"], r["created"])
        out.print(table)
        return
    if source is SourceChoice.lu:
        with _friendly_errors(), err.status("Searching STATEC's open data (first time: a 250 MB download)…"):
            found_lu = StatecClient().search(name, limit=20)
        if not found_lu:
            err.print(f"No Luxembourg company matches {name!r}.")
            raise typer.Exit(1)
        for column in ("Company", "RCS number"):
            table.add_column(column)
        for r in found_lu:
            table.add_row(r["name"], f"LU:{r['number']}")
        out.print(table)
        return
    if source is SourceChoice.be:
        with _friendly_errors(), err.status("Searching the National Bank of Belgium…"):
            belgian = NbbClient().search(name, limit=20)
        if not belgian:
            err.print(f"No Belgian company matches {name!r}.")
            raise typer.Exit(1)
        for column in ("Company", "Enterprise number", "Form", "Status", "Town"):
            table.add_column(column)
        for r in belgian:
            table.add_row(r["name"], f"BE:{r['number']}", r["form"], r["status"], r["town"])
        out.print(table)
        return
    if source is SourceChoice.no:
        with _friendly_errors(), err.status("Searching the Norwegian register of legal entities…"):
            norwegian = BrregClient().search(name, limit=20)
        if not norwegian:
            err.print(f"No Norwegian company matches {name!r}.")
            raise typer.Exit(1)
        for column in ("Company", "Organisation number", "Form", "Status", "Registered"):
            table.add_column(column)
        for r in norwegian:
            table.add_row(r["name"], f"NO:{r['number']}", r["form"], r["status"], r["registered"])
        out.print(table)
        return
    if source is SourceChoice.sk:
        with _friendly_errors(), err.status("Searching the Slovak register of legal persons…"):
            slovak = RuzClient().search(name, limit=20)
        if not slovak:
            err.print(f"No Slovak company matches {name!r}.")
            raise typer.Exit(1)
        for column in ("Company", "IČO", "Status", "Registered"):
            table.add_column(column)
        for r in slovak:
            table.add_row(r["name"], f"SK:{r['ico']}", r["status"], r["registered"])
        out.print(table)
        return
    if source is SourceChoice.ro:
        err.print(
            "ANAF has no name search: look up a Romanian company by its fiscal code (CUI), e.g. "
            "`eurofin show RO:160796`. The CUI is on the company's invoices and website, or at "
            "https://www.listafirme.ro and https://www.onrc.ro."
        )
        raise typer.Exit(1)
    if source is SourceChoice.ee:
        with _friendly_errors(), err.status("Searching the Estonian e-Business Register…"):
            estonian = AriregisterClient().search(name, limit=20)
        if not estonian:
            err.print(f"No Estonian company matches {name!r}.")
            raise typer.Exit(1)
        for column in ("Company", "Registry code", "Form", "Status", "Registered"):
            table.add_column(column)
        for r in estonian:
            table.add_row(r["name"], f"EE:{r['code']}", r["form"], r["status"], r["registered"])
        out.print(table)
        return
    if source is SourceChoice.lv:
        with _friendly_errors(), err.status("Searching the Latvian Register of Enterprises…"):
            latvian = UrClient().search(name, limit=20)
        if not latvian:
            err.print(f"No Latvian company matches {name!r}.")
            raise typer.Exit(1)
        for column in ("Company", "Registration number", "Form", "Registered", "Status"):
            table.add_column(column)
        for r in latvian:
            table.add_row(r["name"], f"LV:{r['regcode']}", r["form"], r["registered"], r["status"])
        out.print(table)
        return
    if source is SourceChoice.fi:
        with _friendly_errors(), err.status("Searching the Finnish business information system…"):
            finnish = PrhClient().search(name, limit=20)
        if not finnish:
            err.print(f"No Finnish company matches {name!r}.")
            raise typer.Exit(1)
        for column in ("Company", "Business ID", "Form", "Postcode", "City", "Industry", "Status"):
            table.add_column(column)
        for f in finnish:
            table.add_row(
                f["name"],
                f"FI:{f['business_id']}",
                f["form"],
                f["postcode"],
                f["city"],
                f["industry"],
                f["status"],
            )
        out.print(table)
        return
    if source is SourceChoice.dk:
        finder = DanishCompanySearch()
        if not finder.available:
            err.print(ACCESS_HELP)
            raise typer.Exit(2)
        with _friendly_errors(), err.status("Searching the Danish company register…"):
            danish = finder.search(name, limit=20)
        if not danish:
            err.print(f"No Danish company matches {name!r}.")
            raise typer.Exit(1)
        for column in ("Company", "CVR", "Form", "Postcode", "City", "Industry", "Status"):
            table.add_column(column)
        for m in danish:
            table.add_row(
                m["name"], f"DK:{m['cvr']}", m["form"], m["postcode"], m["city"], m["industry"], m["status"]
            )
        out.print(table)
        return
    if source is SourceChoice.inpi:
        with _friendly_errors(), err.status("Searching the French company register…"):
            french = FrenchCompanySearch().search(name, limit=20)
        if not french:
            err.print(f"No French company matches {name!r}.")
            raise typer.Exit(1)
        for column in ("Company", "SIREN", "Postcode", "City", "Size"):
            table.add_column(column)
        table.add_column("Revenue (M€)", justify="right")
        for m in french:
            revenue = f"{m['revenue'] / 1e6:,.0f}" if m["revenue"] else ""
            table.add_row(m["name"], m["siren"], m["postcode"], m["city"], m["category"], revenue)
        out.print(table)
        return
    with _friendly_errors(), err.status("Searching filings.xbrl.org…"):
        client = XbrlFilingsClient()
        matches = client.search_entities(name, country=country)
        ticker = split_ticker(name)
        listings = (
            [x for x in TickerLookup().lookup(ticker[0]) if on_exchange(x, ticker[1])] if ticker else []
        )
        by_ticker = {}
        for x in listings:
            if x.lei and x.lei not in by_ticker and (entity := client.get_entity(x.lei)) is not None:
                by_ticker[x.lei] = (entity["name"], f"ticker {x.ticker} · {x.exchange}")
    if not matches and not by_ticker:
        err.print(f"No company matches {name!r}.")
        us = [x for x in listings if x.in_us]
        if us:
            err.print(f"{us[0].ticker} is {us[0].name} ({us[0].exchange}): for US companies, use EdgarTools.")
        raise typer.Exit(1)
    table.add_column("Company")
    table.add_column("LEI")
    table.add_column("Match")
    for lei, (company, how) in by_ticker.items():
        table.add_row(company, lei, how)
    for m in sorted(matches, key=lambda m: m["name"].casefold()):
        if m["lei"] not in by_ticker:
            table.add_row(m["name"], m["lei"], "name")
    out.print(table)


@app.command()
def show(
    company: Annotated[
        str,
        typer.Argument(
            help="Name, ticker, LEI, SIREN, or a country and a name or number (LV:lidl, DK:54562519)."
        ),
    ],
    statement: Annotated[
        StatementChoice, typer.Option("--statement", "-s", help="Which statement to show.")
    ] = StatementChoice.income,
    years: YearsOpt = None,
    from_year: FromOpt = None,
    to_year: ToOpt = None,
    country: Annotated[
        str | None,
        typer.Option(
            "--country",
            "-c",
            help="ISO country code, e.g. FR (see `eurofin countries`).",
            callback=_country_code,
        ),
    ] = None,
    output: Annotated[
        Path | None,
        typer.Option(
            "--output", "-o", help="Also save to .csv, .xlsx or .json (--statement all: .xlsx only)."
        ),
    ] = None,
    copy: CopyOpt = False,
    millions: MillionsOpt = False,
    decimal: DecimalOpt = DecimalChoice.auto,
    source: SourceOpt = SourceChoice.auto,
    consolidated: ConsolidatedOpt = False,
    full: Annotated[
        bool,
        typer.Option(
            "--full",
            help="Every line as the company presents it, instead of the standard items (listed companies).",
        ),
    ] = False,
) -> None:
    """Show a company's financial statements.

    Examples: `eurofin show vinci --from 2021 --to 2024 --copy`,
    `eurofin show vinci -s all -o vinci.xlsx --millions`, `eurofin show vinci --full`.
    """
    with _friendly_errors():
        with err.status(f"Loading {company}…"):
            target = open_company(company, source=source.value, country=country)
            fin = load_financials(target, years, start=from_year, end=to_year, consolidated=consolidated)
            builders = {
                StatementChoice.income: fin.income_statement,
                StatementChoice.balance: fin.balance_sheet,
                StatementChoice.cash_flow: fin.cash_flow,
            }
            chosen = list(builders.values()) if statement is StatementChoice.all else [builders[statement]]
            stmts = [build(full=full) for build in chosen]
            issues = fin.check()
        if fin.basis:
            err.print(f"[italic]Accounts: {fin.basis}.[/italic]")
        for stmt in stmts:
            if stmt.kind == "cash_flow" and stmt.to_df().empty:
                why = (
                    "INPI keys in no cash flow statement of consolidated accounts"
                    if isinstance(target, FrenchCompany) and fin.accounts == "consolidated"
                    else "French statutory accounts have no cash flow statement"
                    if isinstance(target, FrenchCompany)
                    else "no cash flow statement tagged (small and medium-sized Danish companies may omit it)"
                    if isinstance(target, DanishCompany)
                    else "the Finnish open data holds no cash flow statement"
                    if isinstance(target, FinnishCompany)
                    else "Slovak statutory forms hold no cash flow statement"
                    if isinstance(target, SlovakCompany)
                    else "no cash flow statement filed (small Latvian companies need not prepare one)"
                    if isinstance(target, LatvianCompany)
                    else "the Estonian open data holds no cash flow statement"
                    if isinstance(target, EstonianCompany)
                    else "no cash flow statement tagged (small UK companies need not prepare one)"
                    if isinstance(target, UKCompany)
                    else "ANAF publishes no cash flow figures for Romanian companies"
                    if isinstance(target, RomanianCompany)
                    else "the Norwegian register publishes no cash flow figures"
                    if isinstance(target, NorwegianCompany)
                    else "Belgian annual accounts have no cash flow statement"
                    if isinstance(target, BelgianCompany)
                    else "Luxembourg annual accounts have no cash flow statement"
                    if isinstance(target, LuxembourgCompany)
                    else "no cash flow item reported for these years"
                )
                out.print(f"[italic]{stmt.company} — Cash flow: {why}.[/italic]")
                continue
            out.print(_statement_table(stmt))
        _print_issues(issues)
        mark = _decimal_mark(decimal)
        if output is not None:
            if len(stmts) > 1:
                if output.suffix.lower() != ".xlsx":
                    raise ValueError("--statement all can only be saved to an .xlsx file.")
                fin.to_excel(output, millions=millions, full=full)
            else:
                _write(output, stmts[0], millions=millions, decimal=mark)
            err.print(f"Saved to {output}")
        if copy:
            _copy_statements(stmts, millions=millions, decimal=mark)


def _print_issues(issues: list[Issue]) -> None:
    if issues:
        err.print("[bold yellow]Data quality warnings[/] (values are shown as published):")
        for issue in issues:
            err.print(f"  [yellow]•[/] {issue}", highlight=False)


@app.command()
def check(
    company: Annotated[
        str,
        typer.Argument(
            help="Company name, ticker, LEI, SIREN or a national number such as DK:, GB:, RO: or NO:."
        ),
    ],
    years: YearsOpt = None,
    from_year: FromOpt = None,
    to_year: ToOpt = None,
    country: Annotated[
        str | None,
        typer.Option(
            "--country",
            "-c",
            help="ISO country code, e.g. FR (see `eurofin countries`).",
            callback=_country_code,
        ),
    ] = None,
    source: SourceOpt = SourceChoice.auto,
    consolidated: ConsolidatedOpt = False,
) -> None:
    """Check a company's published data: accounting identities, signs, missing years.

    Exits with code 3 when a problem is found, so it can be used in scripts.
    """
    with _friendly_errors(), err.status(f"Checking {company}…"):
        target = open_company(company, source=source.value, country=country)
        fin = load_financials(target, years, start=from_year, end=to_year, consolidated=consolidated)
        issues = fin.check()
    if not issues:
        out.print(f"[green]✓[/] {target.name}: no inconsistency found.")
        return
    _print_issues(issues)
    raise typer.Exit(3)


@app.command()
def ratios(
    company: Annotated[
        str,
        typer.Argument(
            help="Name, ticker, LEI, SIREN, or a country and a name or number (LV:lidl, DK:54562519)."
        ),
    ],
    years: YearsOpt = None,
    from_year: FromOpt = None,
    to_year: ToOpt = None,
    country: Annotated[
        str | None,
        typer.Option(
            "--country",
            "-c",
            help="ISO country code, e.g. FR (see `eurofin countries`).",
            callback=_country_code,
        ),
    ] = None,
    output: Annotated[
        Path | None, typer.Option("--output", "-o", help="Also save to .csv, .xlsx (with formulas) or .json.")
    ] = None,
    copy: CopyOpt = False,
    decimal: DecimalOpt = DecimalChoice.auto,
    source: SourceOpt = SourceChoice.auto,
    consolidated: ConsolidatedOpt = False,
) -> None:
    """Show a company's financial ratios (margins, returns, structure, cash flow).

    Every ratio is computed from the standard statements; "—" means an input is not reported.
    Example: `eurofin ratios vinci --from 2022 -o vinci_ratios.xlsx`.
    """
    with _friendly_errors():
        with err.status(f"Loading {company}…"):
            target = open_company(company, source=source.value, country=country)
            fin = load_financials(target, years, start=from_year, end=to_year, consolidated=consolidated)
            result = fin.ratios()
        out.print(_ratios_table(result))
        mark = _decimal_mark(decimal)
        if output is not None:
            suffix = output.suffix.lower()
            if suffix == ".csv":
                table_to_csv(result.to_df(), output, index_label="ratio", decimal=mark)
            elif suffix == ".xlsx":
                result.to_excel(output)
            elif suffix == ".json":
                result.to_json(output)
            else:
                raise ValueError(f"Unsupported output format {suffix!r}: use .csv, .xlsx or .json.")
            err.print(f"Saved to {output}")
        if copy:
            text = table_to_csv(result.to_df(), None, index_label="ratio", decimal=mark, sep="\t")
            copy_to_clipboard(text or "")
            err.print("Copied to the clipboard: paste it into your spreadsheet (Ctrl+V).")


@app.command()
def history(
    company: Annotated[
        str,
        typer.Argument(
            help="Name, ticker, LEI, SIREN, or a country and a name or number (LV:lidl, DK:54562519)."
        ),
    ],
    metric: Annotated[str, typer.Argument(help="Line item, e.g. revenue (see `eurofin items`).")],
    from_year: FromOpt = None,
    to_year: ToOpt = None,
    country: Annotated[
        str | None,
        typer.Option(
            "--country",
            "-c",
            help="ISO country code, e.g. FR (see `eurofin countries`).",
            callback=_country_code,
        ),
    ] = None,
    output: Annotated[
        Path | None,
        typer.Option("--output", "-o", help="Also save to .csv, .xlsx, .json, or a chart: .png, .svg, .pdf."),
    ] = None,
    title: TitleOpt = None,
    grow: GrowthOpt = False,
    copy: CopyOpt = False,
    millions: MillionsOpt = False,
    decimal: DecimalOpt = DecimalChoice.auto,
    source: SourceOpt = SourceChoice.auto,
    consolidated: ConsolidatedOpt = False,
) -> None:
    """Show one line item over every year available, with the filing behind each value.

    Example: `eurofin history vinci revenue`, `eurofin history 552081317 net_income -o michelin.xlsx`.
    """
    with _friendly_errors():
        _check_history_args(metric, from_year, to_year)  # fail fast, before any download
        name, label, _, per_share = metric_info(metric)
        with err.status(f"Loading every annual report of {company}…"):
            target = open_company(company, source=source.value, country=country)
            frame = load_facts(target, name, start=from_year, end=to_year, consolidated=consolidated)
        grown = growth(frame, start=from_year, end=to_year) if grow else None
        out.print(_history_table(frame, per_share, grown))
        values = frame[["value"]].rename(columns={"value": name})
        export = scale_to_millions(values) if millions and not per_share else values
        if grown is not None:
            _growth_notes(grown, False)
            export = export.join(_growth_columns(grown, millions and not per_share))
        mark = _decimal_mark(decimal)
        if output is not None:
            suffix = output.suffix.lower()
            if suffix == ".csv":
                table_to_csv(
                    export.join(frame.drop(columns="value")), output, index_label="fiscal_year", decimal=mark
                )
            elif suffix == ".xlsx":
                export.join(frame.drop(columns="value")).to_excel(output)
            elif suffix == ".json":
                frame.reset_index().to_json(output, orient="records", indent=2, date_format="iso")
            elif suffix in CHART_FORMATS:
                _save_chart(frame, output, title)
            else:
                raise ValueError(
                    f"Unsupported output format {suffix!r}: use .csv, .xlsx, .json, .png, .svg or .pdf."
                )
            err.print(f"Saved to {output}")
        if copy:
            copy_to_clipboard(
                table_to_csv(export, None, index_label="fiscal_year", decimal=mark, sep="\t") or ""
            )
            err.print("Copied to the clipboard: paste it into your spreadsheet (Ctrl+V).")


class SalesSplit(str, Enum):
    activity = "activity"
    country = "country"


@app.command()
def sales(
    company: Annotated[str, typer.Argument(help="An Estonian company, e.g. EE:10379733.")],
    by: Annotated[SalesSplit, typer.Option("--by", help="Split by activity or by country.")] = (
        SalesSplit.activity
    ),
    from_year: FromOpt = None,
    to_year: ToOpt = None,
    output: Annotated[Path | None, typer.Option("--output", "-o", help="Save to .csv or .xlsx.")] = None,
) -> None:
    """Sales split by activity or country, from Estonian annual reports (since 2019).

    Example: `eurofin sales EE:10379733`, `eurofin sales EE:10003666 --by country -o sales.xlsx`.
    """
    with _friendly_errors():
        target = open_company(company)
        if not isinstance(target, EstonianCompany):
            raise ValueError("Sales splits exist for Estonian companies only, e.g. EE:10379733.")
        if output is not None and output.suffix.lower() not in (".csv", ".xlsx"):
            raise ValueError(f"Unsupported output format {output.suffix!r}: use .csv or .xlsx.")
        with err.status(f"Loading the sales of {company}…"):
            frame = target.sales(by.value, start=from_year, end=to_year)
        if frame.empty:
            err.print(f"{target.name}: no sales by {by.value} in its annual reports.")
            raise typer.Exit(1)
        labels = frame["name"] if by is SalesSplit.country else frame["code"] + " " + frame["name"]
        table = frame.assign(label=labels.str.strip()).pivot_table(
            index="label", columns="fiscal_year", values="value", aggfunc="sum"
        )
        table = table.sort_values(table.columns[-1], ascending=False)
        divisor, unit = _scale(table, set())
        out.print(
            _render(f"{target.name} — Sales by {by.value} (EUR {unit})", table, set(), by.value, divisor)
        )
        for scope, years in frame.groupby("scope")["fiscal_year"].unique().items():
            meaning = {
                "company": "adds up to the revenue of the company itself",
                "group": "adds up to the revenue of the whole group, not of the company alone",
            }.get(str(scope), "does not add up to the revenue in the accounts: use with care")
            err.print(f"{', '.join(str(y) for y in years)}: {meaning}.", highlight=False)
        if output is not None:
            if output.suffix.lower() == ".csv":
                frame.to_csv(output, index=False)
            else:
                frame.to_excel(output, index=False)
            err.print(f"Saved to {output}")


class FactsKind(str, Enum):
    all = "all"
    totals = "totals"
    breakdowns = "breakdowns"


@app.command()
def facts(
    company: Annotated[
        str,
        typer.Argument(
            help="Name, ticker or LEI of a listed company, or DK: / FI: / GB: and a company number."
        ),
    ],
    search: Annotated[
        str | None,
        typer.Argument(
            help="Words that must all appear in the concept name, e.g. revenue or 'lease liabilities'."
        ),
    ] = None,
    year: Annotated[
        int | None, typer.Option("--year", "-y", help="Fiscal year (the latest by default).")
    ] = None,
    kind: Annotated[
        FactsKind,
        typer.Option("--kind", "-k", help="totals (no dimension), breakdowns (segments...) or all."),
    ] = FactsKind.all,
    comparatives: Annotated[
        bool, typer.Option("--comparatives", help="Also the earlier years the report restates.")
    ] = False,
    text: Annotated[
        bool, typer.Option("--text", help="Include text facts (numeric only by default).")
    ] = False,
    limit: Annotated[
        int, typer.Option("--limit", "-n", help="Rows shown (every row goes to --output).")
    ] = 50,
    output: Annotated[
        Path | None, typer.Option("--output", "-o", help="Save to .csv, .xlsx or .json.")
    ] = None,
    country: Annotated[
        str | None,
        typer.Option(
            "--country",
            "-c",
            help="ISO country code, e.g. FR (see `eurofin countries`).",
            callback=_country_code,
        ),
    ] = None,
    source: SourceOpt = SourceChoice.auto,
    consolidated: ConsolidatedOpt = False,
) -> None:
    """Every figure an XBRL report tags, filtered: extension concepts and segment breakdowns included.

    The statements map ~40 standard items; this shows everything else, as reported.

    Example: `eurofin facts vinci revenue --kind breakdowns`, `eurofin facts vinci -y 2024 -o vinci.xlsx`.
    """
    with _friendly_errors():
        with err.status(f"Loading the report of {company}…"):
            target = open_company(company, source=source.value, country=country)
            report = load_report(target, year, consolidated=consolidated)
            dimensional = {"all": None, "totals": False, "breakdowns": True}[kind.value]
            frame = report.query(search, dimensional=dimensional, own_year=not comparatives, text=text)
        title = f"{target.name} — report {report.id}, fiscal {report.fiscal_year}: {len(frame)} facts"
        if frame.empty:
            err.print(f"{title}. Try fewer words, --kind all or --comparatives.")
            raise typer.Exit(1)
        table = Table(title=title, title_justify="left", header_style="bold")
        table.add_column("concept", overflow="fold")
        table.add_column("value", justify="right")
        table.add_column("unit", no_wrap=True)
        table.add_column("period", no_wrap=True)
        table.add_column("dimensions", overflow="fold")
        for row in frame.head(limit).to_dict(orient="records"):
            value = row["value"]
            shown = f"{value + 0.0:,.0f}" if isinstance(value, float) and value == int(value) else str(value)
            if isinstance(value, str) and len(value) > 80:
                shown = value[:80] + "…"
            start = row["period_start"]
            period = f"{start} to {row['period_end']}" if start is not None else str(row["period_end"])
            unit = str(row["unit"] or "").split(":", 1)[-1]
            table.add_row(row["concept"], shown, unit, period, row["dimensions"])
        out.print(table)
        if len(frame) > limit:
            err.print(f"{len(frame) - limit} more rows: raise --limit or save them with -o.")
        if output is not None:
            suffix = output.suffix.lower()
            if suffix == ".csv":
                frame.to_csv(output, index=False)
            elif suffix == ".xlsx":
                frame.to_excel(output, index=False)
            elif suffix == ".json":
                frame.to_json(output, orient="records", indent=2, date_format="iso")
            else:
                raise ValueError(f"Unsupported output format {suffix!r}: use .csv, .xlsx or .json.")
            err.print(f"Saved to {output}")


def _history_table(frame: pd.DataFrame, per_share: bool, grown: pd.DataFrame | None = None) -> Table:
    units = sorted({str(u) for u in frame["unit"].dropna()})
    currency = "/".join(u.split(":", 1)[-1] for u in units) or "?"
    values = frame[["value"]].T
    divisor, unit = (1.0, "per share") if per_share else _scale(values, set())
    title = f"{frame.attrs['company']} — {frame.attrs['label']} ({currency} {unit})".replace(" )", ")")
    table = Table(title=title, title_justify="left", header_style="bold")
    table.add_column("year", no_wrap=True)
    table.add_column("value", justify="right", no_wrap=True)
    by_year: dict[Any, list[str]] = {}
    if grown is not None:
        texts = _growth_texts(grown, "per_share" if per_share else "amount", divisor)
        by_year = {year: list(row) for year, *row in texts.itertuples()}
        table.add_column(f"since {grown['start_year'].iloc[0]}", justify="right", no_wrap=True)
        table.add_column("%", justify="right", no_wrap=True)
    table.add_column("concept", overflow="fold")
    table.add_column("period", no_wrap=True)
    table.add_column("filing", no_wrap=True)
    for year, row in frame.iterrows():
        start, end = row["period_start"], row["period_end"]
        period = f"{start} to {end}" if start is not None and end is not None else str(end or "")
        filing = row["filing_id"] or "no report"
        since = [] if grown is None else by_year.get(year, ["", ""])
        value = _fmt(float(row["value"]), per_share, divisor)
        table.add_row(str(year), value, *since, row["concept"] or "", period, filing)
    return table


def _growth_texts(grown: pd.DataFrame, unit: str, divisor: float) -> pd.DataFrame:
    """The change and percentage columns as shown on screen; ``unit`` as in ``Ratio.unit``."""

    def change(value: float) -> str:
        if math.isnan(value):
            return "—"
        if unit == "percent":
            return signed(f"{value * 100:.1f} pts", value)
        if unit == "times":
            return signed(f"{value:.2f}x", value)
        return signed(_fmt(value, unit == "per_share", divisor), value)

    def percent(value: float) -> str:
        if value >= 10:  # "+26762429.1%" from a tiny start says less than the multiple
            return f"×{1 + value:,.0f}"
        return signed(format_ratio(value, "percent"), value)

    return pd.DataFrame(
        {
            "change": [change(float(v)) for v in grown["change"]],
            "%": [percent(float(v)) for v in grown["change_pct"]],
        },
        index=grown.index,
    )


def _growth_columns(grown: pd.DataFrame, millions: bool) -> pd.DataFrame:
    """The change and percentage columns of an exported table."""
    return pd.DataFrame(
        {"change": grown["change"] / (1e6 if millions else 1.0), "change_pct": grown["change_pct"]}
    )


def _growth_notes(grown: pd.DataFrame, is_ratio: bool) -> None:
    first, last = int(grown["start_year"].iloc[0]), int(grown["end_year"].iloc[-1])
    inflation = "" if is_ratio else ", not adjusted for inflation"
    err.print(f"Change from {first} to {last}{inflation}.", highlight=False)
    unknown = [str(name) for name in grown.index[grown["change"].isna()]]
    if unknown:
        err.print(
            f"No growth for {', '.join(unknown)}: no figure for one of the two years, or fiscal years "
            "of different lengths or currencies.",
            highlight=False,
        )
    if not is_ratio and (grown["change"].notna() & grown["change_pct"].isna()).any():
        err.print("No % where the starting figure is zero or negative.", highlight=False)


@app.command("compare")
def compare_cmd(
    companies: Annotated[list[str], typer.Argument(help="Company names or LEIs.")],
    metric: Annotated[
        str,
        typer.Option(
            "--metric",
            "-m",
            help="Line item or ratio, e.g. revenue or operating_margin (see `eurofin items`).",
        ),
    ],
    years: YearsOpt = None,
    from_year: FromOpt = None,
    to_year: ToOpt = None,
    output: Annotated[
        Path | None,
        typer.Option("--output", "-o", help="Also save to .csv, .xlsx, or a chart: .png, .svg, .pdf."),
    ] = None,
    title: TitleOpt = None,
    grow: GrowthOpt = False,
    copy: CopyOpt = False,
    millions: MillionsOpt = False,
    decimal: DecimalOpt = DecimalChoice.auto,
    source: SourceOpt = SourceChoice.auto,
    consolidated: ConsolidatedOpt = False,
) -> None:
    """Compare one line item or ratio across companies (listed, French, or both).

    Example: `eurofin compare vinci airbus michelin -m revenue --from 2022 --copy --millions`,
    `eurofin compare EE:selver "EE:rimi eesti food" -m revenue --from 2019 --growth`.
    """
    with _friendly_errors():
        ratio = next((r for r in RATIOS if r.name == metric), None)
        if ratio is not None:
            name, label, per_share = ratio.name, ratio.label, False
        else:
            name, label, _, per_share = metric_info(metric)
        with err.status("Loading companies…"):
            table = compare(
                companies,
                name,
                years=years,
                start=from_year,
                end=to_year,
                source=source.value,
                consolidated=consolidated,
            )
        grown = growth(table, start=from_year, end=to_year) if grow else None
        if ratio is not None and ratio.unit != "amount":
            texts = _growth_texts(grown, ratio.unit, 1.0).drop(columns="%") if grown is not None else None
            out.print(_render_ratio(f"{label} ({ratio.formula})", table, ratio.unit, texts))
        else:
            rows = set(table.index) if per_share else set()
            divisor, unit = (1.0, "per share") if per_share else _scale(table, set())
            kind = "per_share" if per_share else "amount"
            texts = _growth_texts(grown, kind, divisor) if grown is not None else None
            out.print(_render(f"{label} ({unit or 'units'})", table, rows, "company", divisor, extra=texts))
        if warning := mixed_accounts_warning(table.attrs.get("accounts", {})):
            err.print(f"[yellow]⚠ {warning}[/yellow]")
        is_amount = ratio is None or ratio.unit == "amount"
        if grown is not None:
            _growth_notes(grown, not is_amount)
        in_millions = millions and not per_share and is_amount
        export = scale_to_millions(table) if in_millions else table
        if grown is not None:
            export = export.join(_growth_columns(grown, in_millions))
        mark = _decimal_mark(decimal)
        if output is not None:
            suffix = output.suffix.lower()
            if suffix == ".csv":
                table_to_csv(export, output, index_label="company", decimal=mark)
            elif suffix == ".xlsx":
                export.to_excel(output)
            elif suffix in CHART_FORMATS:
                _save_chart(table, output, title)
            else:
                raise ValueError(
                    f"Unsupported output format {suffix!r}: use .csv, .xlsx, .png, .svg or .pdf."
                )
            err.print(f"Saved to {output}")
        if copy:
            copy_to_clipboard(table_to_csv(export, None, index_label="company", decimal=mark, sep="\t") or "")
            err.print("Copied to the clipboard: paste it into your spreadsheet (Ctrl+V).")


_SK_TABLES = {1: "A", 2: "P", 3: "V"}  # Slovak form tables: assets, equity and liabilities, income


@app.command()
def items(
    statement: Annotated[StatementChoice, typer.Option("--statement", "-s", help="Filter by statement.")] = (
        StatementChoice.all
    ),
    source: SourceOpt = SourceChoice.esef,
) -> None:
    """List the line items (metrics) and the IFRS concepts or French cerfa lines behind them."""
    kind = {"income": "income", "balance": "balance", "cash-flow": "cash_flow", "all": None}[statement.value]
    table = Table(header_style="bold", show_lines=True)
    table.add_column("item", no_wrap=True)
    table.add_column("statement", no_wrap=True)
    table.add_column("label")
    if source is SourceChoice.gb:
        table.add_column("FRS 102 concept (uk:)", overflow="fold")
        for uk in UK_LINE_ITEMS:
            if kind is None or uk.statement == kind:
                table.add_row(uk.name, uk.statement, uk.label, "\n".join(uk.concepts))
    if source is SourceChoice.lu:
        table.add_column("STATEC line (lu:)", overflow="fold")
        for lu in LU_LINE_ITEMS:
            if kind is None or lu.statement == kind:
                table.add_row(lu.name, lu.statement, lu.label, lu.layouts["lu"][0].code)
        out.print(table)
        return
    if source is SourceChoice.be:
        table.add_column("Heading code (be:)", overflow="fold")
        for be in BE_LINE_ITEMS:
            if kind is None or be.statement == kind:
                table.add_row(be.name, be.statement, be.label, be.layouts["be"][0].code)
        out.print(table)
        return
    if source is SourceChoice.no:
        table.add_column("Figure of the published accounts (no:)", overflow="fold")
        for no in NO_LINE_ITEMS:
            if kind is None or no.statement == kind:
                table.add_row(no.name, no.statement, no.label, no.layouts["no"][0].code)
        out.print(table)
        return
    if source is SourceChoice.ro:
        table.add_column("ANAF indicators (ro:)", overflow="fold")
        for ro in RO_LINE_ITEMS:
            if kind is None or ro.statement == kind:
                table.add_row(ro.name, ro.statement, ro.label, cerfa_formula(ro.layouts["ro"], prefix=""))
        out.print(table)
        return
    if source is SourceChoice.ee:
        table.add_column("open data element (ee:)", overflow="fold")
        for ee in EE_LINE_ITEMS:
            if kind is None or ee.statement == kind:
                table.add_row(ee.name, ee.statement, ee.label, "\n".join(x.code for x in ee.layouts["ee"]))
        out.print(table)
        return
    if source is SourceChoice.lv:
        table.add_column("open data column (lv:)", overflow="fold")
        for lv in LV_LINE_ITEMS:
            if kind is None or lv.statement == kind:
                table.add_row(lv.name, lv.statement, lv.label, "\n".join(x.code for x in lv.layouts["lv"]))
        out.print(table)
        return
    if source is SourceChoice.sk:
        table.add_column("form rows: standard (Úč POD)", overflow="fold")
        table.add_column("micro entities (Úč MUJ)", overflow="fold")
        for sk in SK_LINE_ITEMS:
            if kind is None or sk.statement == kind:
                cells = [
                    " + ".join(f"{_SK_TABLES[line.page]}{int(line.code):03d}" for line in sk.layouts[t])
                    or "—"
                    for t in ("699", "687")
                ]
                table.add_row(sk.name, sk.statement, sk.label, *cells)
        out.print(table)
        return
    if source is SourceChoice.fi:
        table.add_column("Finnish SBR code (fi_MC:)", overflow="fold")
        for fi in FI_LINE_ITEMS:
            if kind is None or fi.statement == kind:
                table.add_row(
                    fi.name, fi.statement, fi.label, "\n".join(c.removeprefix("fi_MC:") for c in fi.concepts)
                )
        out.print(table)
        return
    if source is SourceChoice.dk:
        table.add_column("Danish GAAP concept (fsa:)", overflow="fold")
        for dk in DK_LINE_ITEMS:
            if kind is None or dk.statement == kind:
                table.add_row(
                    dk.name, dk.statement, dk.label, "\n".join(c.removeprefix("fsa:") for c in dk.concepts)
                )
        out.print(table)
        return
    if source is SourceChoice.inpi:
        table.add_column("complete accounts (C)", overflow="fold")
        table.add_column("simplified accounts (S)", overflow="fold")
        table.add_column("consolidated (K)", overflow="fold")
        for fr in french_items_all():
            if kind is None or fr.statement == kind:
                cells = [
                    cerfa_formula(fr.layouts.get(t, ()), prefix="").replace("+", " + ").replace("-", " − ")
                    or "—"
                    for t in ("C", "S", "K")
                ]
                table.add_row(fr.name, fr.statement, fr.label, *cells)
        out.print(table)
        return
    table.add_column("IFRS concepts (ifrs-full:)", overflow="fold")
    for item in LINE_ITEMS:
        if kind is None or item.statement == kind:
            concepts = "\n".join(c.removeprefix("ifrs-full:") for c in item.concepts)
            table.add_row(item.name, item.statement, item.label, concepts)
    out.print(table)
    if kind is None:
        out.print(_ratio_list())


def _ratio_list() -> Table:
    table = Table(title="Ratios (eurofin ratios, compare -m)", title_justify="left", header_style="bold")
    for column in ("ratio", "label", "formula", "accounts"):
        table.add_column(column, overflow="fold")
    for ratio in RATIOS:
        table.add_row(ratio.name, ratio.label, ratio.formula, ", ".join(ratio.accounts))
    return table


CompanyArg = Annotated[
    str, typer.Argument(help="Name, ticker or LEI of a listed company, e.g. vinci or MC.PA.")
]
CountryOpt = Annotated[
    str | None,
    typer.Option(
        "--country", "-c", help="ISO country code, e.g. FR (see `eurofin countries`).", callback=_country_code
    ),
]


def _listed(company: str, country: str | None) -> Company:
    """A listed company: annual report text exists only in ESEF reports."""
    target = open_company(company, source="auto", country=country, listed_only=True)
    if not isinstance(target, Company):
        raise ValueError(
            f"{target.name}: annual report text, links and details come from ESEF reports, which "
            "only listed companies publish. National registries give the figures only; for a "
            "listed company, give its name, ticker or LEI."
        )
    return target


@app.command()
def filings(company: CompanyArg, country: CountryOpt = None) -> None:
    """List a listed company's reports on filings.xbrl.org, with a link to read each one.

    Example: `eurofin filings vinci`.
    """
    with _friendly_errors():
        with err.status(f"Listing the reports of {company}…"):
            target = _listed(company, country)
            reports = target.filings()
        table = Table(title=f"{target.name} — reports (LEI {target.lei})", title_justify="left")
        for column in ("closing date", "fiscal year", "added", "errors", "viewer"):
            table.add_column(column, overflow="fold", no_wrap=column != "viewer")
        for filing in reports:
            table.add_row(
                filing.period_end.isoformat(),
                str(filing.fiscal_year),
                (filing.date_added or "")[:10],
                "" if filing.error_count is None else str(filing.error_count),
                filing.viewer_url or filing.package_link or "",
            )
        out.print(table)
        err.print("Interim reports are listed too; `eurofin open` opens the latest annual one.")


@app.command("open")
def open_report(
    company: CompanyArg,
    year: Annotated[int | None, typer.Option("--year", "-y", help="Fiscal year (default: latest).")] = None,
    country: CountryOpt = None,
) -> None:
    """Open a listed company's annual report in the web browser.

    Example: `eurofin open vinci --year 2024`.
    """
    with _friendly_errors():
        with err.status(f"Finding the annual report of {company}…"):
            filing = _listed(company, country).annual_report(year)
        link = filing.open()
        out.print(link or "This report has no link.")


@app.command()
def info(company: CompanyArg, country: CountryOpt = None) -> None:
    """What a listed company's latest annual report says about it: legal form, address, activities.

    Example: `eurofin info asml`.
    """
    with _friendly_errors():
        with err.status(f"Reading the annual report of {company}…"):
            details = _listed(company, country).info()
        table = Table(show_header=False, box=None)
        table.add_column(style="bold", no_wrap=True)
        table.add_column(overflow="fold")
        for key, value in details.items():
            table.add_row(key.replace("_", " "), value)
        out.print(table)


@app.command()
def notes(
    company: CompanyArg,
    topic: Annotated[
        str | None,
        typer.Argument(help="Note to print, e.g. 'income tax' or 'goodwill'. Omit to list the notes."),
    ] = None,
    year: Annotated[int | None, typer.Option("--year", "-y", help="Fiscal year (default: latest).")] = None,
    in_text: Annotated[
        bool, typer.Option("--in-text", help="With a topic: list the notes whose text mentions it.")
    ] = False,
    country: CountryOpt = None,
    output: Annotated[Path | None, typer.Option("--output", "-o", help="Save the text to a file.")] = None,
) -> None:
    """Read the notes to the accounts of a listed company's annual report.

    Example: `eurofin notes vinci` lists them, `eurofin notes vinci "income tax"` prints one.
    """
    with _friendly_errors():
        with err.status(f"Reading the annual report of {company}…"):
            found = _listed(company, country).notes(year)
        if not len(found):
            raise ValueError(
                f"The {found.fiscal_year} report of {found.company} tags no note as text "
                "(ESEF requires it from fiscal year 2022). Try `eurofin open` to read the report."
            )
        if topic is None or in_text:
            listed = found.search(topic, in_text=True) if topic else found
            table = Table(title=f"{found.company} {found.fiscal_year} — notes", title_justify="left")
            for column in ("title", "concept", "characters"):
                table.add_column(
                    column, overflow="fold", justify="right" if column == "characters" else "left"
                )
            for note in listed:
                table.add_row(note.title, note.concept, f"{len(note.text):,}")
            out.print(table)
            return
        try:
            note = found[topic]
        except KeyError as exc:
            raise ValueError(f"{exc.args[0]} Use --in-text to search the text.") from exc
        text = str(note)
        if output is not None:
            output.write_text(text, encoding="utf-8")
            err.print(f"Saved to {output}")
        else:
            out.print(f"[bold]{note.title}[/bold] [dim]({note.concept})[/dim]\n", highlight=False)
            out.print(note.text, highlight=False, markup=False)


@app.command()
def latest(
    country: Annotated[
        str | None,
        typer.Option(
            "--country",
            "-c",
            help="ISO country code, e.g. FR (see `eurofin countries`).",
            callback=_country_code,
        ),
    ] = None,
    year: Annotated[int | None, typer.Option("--year", "-y", help="Fiscal year of the reports.")] = None,
    limit: Annotated[int, typer.Option("--limit", "-n", help="Number of reports.")] = 30,
    output: Annotated[
        Path | None, typer.Option("--output", "-o", help="Also save to .csv, .xlsx or .json.")
    ] = None,
) -> None:
    """The reports most recently filed by listed companies, newest first.

    Example: `eurofin latest --country FR`, `eurofin latest -c DK -y 2025 -n 200 -o dk.xlsx`.
    """
    with _friendly_errors():
        with err.status("Reading the latest reports on filings.xbrl.org…"):
            frame = latest_filings(country, year=year, limit=limit)
        where = f" — {country.upper()}" if country else ""
        table = Table(title=f"Latest reports{where}", title_justify="left", header_style="bold")
        for column in ("added", "company", "country", "closing date", "LEI"):
            table.add_column(column, overflow="fold", no_wrap=column in ("added", "closing date", "LEI"))
        for row in frame.itertuples():
            table.add_row(
                str(row.added), str(row.company), str(row.country), str(row.period_end), str(row.lei)
            )
        out.print(table)
        if output is not None:
            suffix = output.suffix.lower()
            if suffix == ".csv":
                frame.to_csv(output, index=False)
            elif suffix == ".xlsx":
                frame.to_excel(output, index=False)
            elif suffix == ".json":
                frame.to_json(output, orient="records", indent=2, date_format="iso")
            else:
                raise ValueError(f"Unsupported output format {suffix!r}: use .csv, .xlsx or .json.")
            err.print(f"Saved to {output}")
        err.print("Read one with `eurofin show <LEI>`; interim reports are included.")


@app.command()
def find(
    name: Annotated[str, typer.Argument(help="Part of the company name, e.g. tallink.")],
    sources: Annotated[
        list[str] | None,
        typer.Option(
            "--in",
            help="Where to search: listed, FR, DK, FI, LV, EE (repeat the option). Default: listed, FR, "
            "FI, LV; DK with CVR credentials; EE once its register is cached.",
        ),
    ] = None,
    limit: Annotated[int, typer.Option("--limit", "-n", help="Matches per source.")] = 5,
) -> None:
    """Find a company everywhere at once: listed companies and national registries.

    Example: `eurofin find tallink`, `eurofin find nokia --in listed --in FI`.
    """
    with _friendly_errors():
        with err.status(f"Searching {name!r} in every source…"):
            frame = find_company(name, sources=sources, limit=limit)
        for source, message in frame.attrs.get("errors", {}).items():
            err.print(f"[yellow]{source}: search failed ({message})[/yellow]")
        if frame.empty:
            err.print(f"No company matches {name!r}.")
            raise typer.Exit(1)
        table = Table(header_style="bold", show_lines=False)
        for column in ("company", "id (for eurofin show)", "country", "details"):
            table.add_column(column, overflow="fold", no_wrap=column.startswith("id"))
        previous = None
        for row in frame.to_dict(orient="records"):
            if row["source"] != previous:
                table.add_section()
                table.add_row(f"[bold]{row['source']}[/bold]", "", "", "")
                previous = row["source"]
            table.add_row(str(row["company"]), str(row["id"]), str(row["country"]), str(row["details"]))
        out.print(table)
        err.print("Show one with `eurofin show <id>`.")


@app.command("screen")
def screen_command(
    country: Annotated[str, typer.Argument(help="EE (Estonia), LV (Latvia) or RO (Romania).")],
    metric: Annotated[
        str, typer.Option("--metric", "-m", help="Line item or ratio to rank by (e.g. net_margin).")
    ] = "revenue",
    year: Annotated[
        int | None, typer.Option("--year", "-y", help="Fiscal year (default: latest filed).")
    ] = None,
    top: Annotated[int, typer.Option("--top", "-n", help="Number of companies.")] = 25,
    consolidated: Annotated[
        bool, typer.Option("--consolidated", help="Rank groups by their consolidated figures.")
    ] = False,
    ascending: Annotated[
        bool, typer.Option("--ascending", help="Smallest values first (largest losses for net_income).")
    ] = False,
    min_revenue: Annotated[
        float | None,
        typer.Option("--min-revenue", help="Only companies with at least this revenue (e.g. 10e6)."),
    ] = None,
    sector: Annotated[
        str | None,
        typer.Option("--sector", help="Activity code prefix (NACE / CAEN), e.g. 29 car makers; RO only."),
    ] = None,
    since: Annotated[
        int | None,
        typer.Option(
            "--since",
            help="Rank by growth in % since this fiscal year, among companies with revenue of at least "
            "--min-revenue in both years (1 million unless given).",
        ),
    ] = None,
    output: Annotated[
        Path | None, typer.Option("--output", "-o", help="Also save to .csv, .xlsx or .json.")
    ] = None,
) -> None:
    """Rank every company of a country, listed or not, by one figure or ratio, or by growth.

    Example: `eurofin screen EE`, `eurofin screen LV -m net_income -y 2024 --ascending`,
    `eurofin screen EE -m net_margin --min-revenue 10e6`,
    `eurofin screen EE -m total_assets --consolidated -n 100 -o ee.xlsx`, `eurofin screen RO --sector 29`,
    `eurofin screen EE --since 2019 --min-revenue 50e6`.
    """
    with _friendly_errors():
        label = {"EE": "the Estonian", "LV": "the Latvian", "RO": "the Romanian"}.get(
            country.upper(), "the national"
        )
        with err.status(f"Ranking the companies in {label} registry's open data…"):
            frame = screen(
                country,
                metric,
                year=year,
                top=top,
                consolidated=consolidated,
                ascending=ascending,
                min_revenue=min_revenue,
                sector=sector,
                since=since,
            )
        if frame.empty:
            err.print("No company reports this figure for that year (yet).")
            raise typer.Exit(1)
        kind = "groups" if consolidated else "companies"
        unit = next((r.unit for r in RATIOS if r.name == metric), None)
        if sector is not None:
            kind += f" in activity {sector}*"
        if since is not None and min_revenue is None:
            min_revenue = GROWTH_MIN_REVENUE
        if min_revenue is not None:
            kind += f" with revenue of at least {min_revenue:,.0f}"
            kind += " in both years" if since is not None else ""
        first = frame.iloc[0]
        title = f"{country.upper()} {kind} by "
        if since is None:
            title += f"{metric}, fiscal year {first['fiscal_year']} ({first['currency']})"
            columns = ["#", "company", "id", metric, "closing date"]
        else:
            title += f"growth of {metric} from {since} to {first['fiscal_year']} ({first['currency']})"
            columns = ["#", "company", "id", str(since), str(first["fiscal_year"]), "change", "%"]
            texts = _growth_texts(frame.set_index("rank"), "amount", 1.0)
        table = Table(title=title, title_justify="left", header_style="bold")
        for column in columns:
            left = column in ("company", "id", "closing date")
            table.add_column(column, justify="left" if left else "right", overflow="fold")
        for row in frame.to_dict(orient="records"):
            value = float(row["value"])
            shown = format_ratio(value, unit) if unit else f"{value:,.0f}"
            start = [str(row["rank"]), str(row["company"]), str(row["id"])]
            if since is None:
                table.add_row(*start, shown, str(row["period_end"]))
            else:
                grown = [str(text) for text in texts.loc[row["rank"]]]
                table.add_row(*start, f"{float(row['start_value']):,.0f}", shown, *grown)
        out.print(table)
        if since is not None:
            err.print(
                "Growth is not adjusted for inflation, and can come from a merger or a change of activity. "
                "Companies whose growth cannot be measured are left out."
            )
        if output is not None:
            suffix = output.suffix.lower()
            if suffix == ".csv":
                frame.to_csv(output, index=False)
            elif suffix == ".xlsx":
                frame.to_excel(output, index=False)
            elif suffix == ".json":
                frame.to_json(output, orient="records", indent=2, date_format="iso")
            else:
                raise ValueError(f"Unsupported output format {suffix!r}: use .csv, .xlsx or .json.")
            err.print(f"Saved to {output}")
        err.print("Open one with `eurofin show <id>`.")


_SEARCH_SOURCES = {
    "FR": "inpi",
    "DK": "dk",
    "FI": "fi",
    "LV": "lv",
    "EE": "ee",
    "GB": "gb",
    "NO": "no",
    "BE": "be",
    "LU": "lu",
}


@app.command("countries")
def countries_command(
    code: Annotated[
        str | None,
        typer.Argument(help="A country code (FR, DK, LU...) or name, to see how to look up its companies."),
    ] = None,
) -> None:
    """Countries covered, their codes (ISO 3166-1 alpha-2) and how to name a company of each.

    Use the code with --country to narrow a search by name (`eurofin show total --country FR`),
    or before a registry number (`eurofin show DK:54562519`).

    Example: `eurofin countries`, `eurofin countries lu`.
    """
    from eurofin.countries import COUNTRIES, country

    with _friendly_errors():
        if code is not None:
            found = country(code)
            if found is None:
                raise ValueError(
                    f"eurofin has nothing for {code.upper()!r}: `eurofin countries` lists the codes."
                )
            _print_country(found)
            return
    table = Table(title="Countries and codes (ISO 3166-1 alpha-2)", title_justify="left", show_lines=False)
    table.add_column("code", style="bold")
    table.add_column("country")
    table.add_column("listed groups")
    table.add_column("every company: registry number", overflow="fold")
    order = sorted(COUNTRIES, key=lambda c: (c.registry is None, not c.listed, c.name))
    for c in order:
        listed = "[green]yes[/]" if c.listed else "[dim]no[/]"
        registry = (
            f"{c.number} [dim](e.g. {c.example})[/]" if c.registry else f"[dim]not covered: {c.note}[/]"
        )
        table.add_row(c.code, c.name, listed, registry)
    out.print(table)
    out.print(
        "Listed group by name in one country: [bold]eurofin show NAME --country FR[/]. "
        "Any company of a registry: [bold]eurofin show DK:54562519[/]. "
        "Details: [bold]eurofin countries DK[/].",
        highlight=False,
    )


def _print_country(c: Country) -> None:
    out.print(f"[bold]{c.name}[/] ({c.code})", highlight=False)
    if c.listed:
        out.print(
            f"  Listed groups: consolidated IFRS accounts from their annual reports (ESEF).\n"
            f"    eurofin search NAME --country {c.code}\n    eurofin show NAME --country {c.code}",
            highlight=False,
        )
    else:
        out.print(
            "  Listed groups: not covered (their reports are not on filings.xbrl.org).", highlight=False
        )
    if c.registry:
        out.print(f"  Every company: {c.registry}.", highlight=False)
        out.print(f"    Registry number: {c.number}", highlight=False)
        if c.code in _SEARCH_SOURCES:
            out.print(f"    eurofin search NAME --source {_SEARCH_SOURCES[c.code]}", highlight=False)
        out.print(f"    eurofin show {c.example}", highlight=False)
        if c.note:
            out.print(f"    Note: {c.note}.", highlight=False)
    else:
        out.print(f"  Other companies: not covered ({c.note}).", highlight=False)


_GUIDE: list[tuple[str, list[tuple[str, str]]]] = [
    (
        "Find a company",
        [
            ("find NAME", "search every source at once (listed groups and national registries)"),
            ("search NAME", "listed groups by name or ticker, with their LEI (--source for one registry)"),
            ("countries [CODE]", "country codes, and how to write a registry number (DK:, LU:...)"),
        ],
    ),
    (
        "Financial statements",
        [
            ("show COMPANY", "income statement, last 3 years (-s balance, cash-flow, all; --full)"),
            ("show COMPANY -o file.xlsx", "save to Excel or CSV (--copy: to the clipboard)"),
            ("history COMPANY ITEM", "one item over every year available"),
            ("sales EE:10379733", "sales by activity or country (Estonia)"),
            ("facts COMPANY TEXT", "every figure a report tags, with its XBRL concept"),
            ("items", "the standard items and ratios (--source for a registry's own lines)"),
        ],
    ),
    (
        "Analyse",
        [
            ("ratios COMPANY", "margins, returns, structure, cash flow, with their formulas"),
            ("compare A B C -m ITEM", "several companies side by side, one item or ratio"),
            ("screen COUNTRY", "rank every company of a country (EE, LV, RO) by one figure"),
            ("check COMPANY", "what does not add up in the published data"),
        ],
    ),
    (
        "Annual report of a listed group",
        [
            ("filings COMPANY", "its reports, with links"),
            ("notes COMPANY [TITLE]", "the notes to the accounts, as text"),
            ("info COMPANY", "legal form, address, activities, parent"),
            ("open COMPANY", "open the report in the browser"),
            ("latest [COUNTRY]", "the newest reports filed in Europe"),
        ],
    ),
    ("With Claude", [("mcp", "start the MCP server, so Claude answers with real figures")]),
]


@app.command("help")
def help_command() -> None:
    """Every command at a glance, with what it is for.

    Example: `eurofin help`; then `eurofin show --help` for one command's options.
    """
    table = Table(box=None, show_header=False, pad_edge=False, padding=(0, 2, 0, 0))
    table.add_column("command", style="bold cyan", no_wrap=True)
    table.add_column("what it does", overflow="fold")
    for i, (section, commands) in enumerate(_GUIDE):
        if i:
            table.add_row("", "")
        table.add_row(f"[bold yellow]{section}[/]", "")
        for command, description in commands:
            table.add_row(f"  eurofin {command}", description)
    out.print(table)
    out.print(
        "\nCOMPANY is a name, a ticker, an LEI, a SIREN, or a country and a name or number "
        "(LV:lidl, DK:54562519: see [bold]eurofin countries[/]).\n"
        "Options of one command: [bold]eurofin show --help[/]. Docs: https://github.com/pm-alexandre/eurofin",
        highlight=False,
    )


@app.command()
def mcp() -> None:
    """Start the MCP server (stdio), for Claude Desktop or any MCP client."""
    from eurofin.mcp_server import run

    run()


if __name__ == "__main__":  # pragma: no cover
    app()
