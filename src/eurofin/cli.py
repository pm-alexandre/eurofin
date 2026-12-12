"""Command-line interface: ``eurofin show``, ``eurofin compare``, ``eurofin mcp``..."""

from __future__ import annotations

import logging
import math
from collections.abc import Iterator
from contextlib import contextmanager
from enum import Enum
from pathlib import Path
from typing import Annotated

import httpx
import pandas as pd
import typer
from rich.console import Console
from rich.logging import RichHandler
from rich.table import Table

from eurofin import __version__
from eurofin.checks import Issue
from eurofin.company import Company, compare
from eurofin.concepts import LINE_ITEMS, get_item
from eurofin.exceptions import EurofinError
from eurofin.sources.xbrl_filings import XbrlFilingsClient
from eurofin.statements import Statement

app = typer.Typer(
    name="eurofin",
    help="European company financial statements from official ESEF (XBRL) annual reports.",
    no_args_is_help=True,
    add_completion=False,
)
out = Console()
err = Console(stderr=True)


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


def _fmt(value: float, per_share: bool) -> str:
    if math.isnan(value):
        return "—"
    return f"{value:,.2f}" if per_share else f"{value / 1e6:,.0f}"


def _render(title: str, frame: pd.DataFrame, per_share_rows: set[str], first_column: str) -> Table:
    table = Table(title=title, title_justify="left", header_style="bold")
    table.add_column(first_column)
    for col in frame.columns:
        table.add_column(str(col), justify="right")
    for label, row in frame.iterrows():
        per_share = str(label) in per_share_rows
        table.add_row(str(label), *(_fmt(float(v), per_share) for v in row))
    return table


def _statement_table(stmt: Statement) -> Table:
    per_share = {i.name for i in LINE_ITEMS if i.per_share}
    currency = "/".join(stmt.currencies) or "?"
    names = {"income": "Income statement", "balance": "Balance sheet", "cash_flow": "Cash flow"}
    note = f"{currency} millions" + (
        f", per share in {currency}" if per_share & set(stmt.to_df().index) else ""
    )
    return _render(f"{stmt.company} — {names[stmt.kind]} ({note})", stmt.to_df(), per_share, "item")


def _write(path: Path, stmt: Statement) -> None:
    suffix = path.suffix.lower()
    if suffix == ".csv":
        stmt.to_csv(path)
    elif suffix == ".xlsx":
        stmt.to_excel(path)
    elif suffix == ".json":
        stmt.to_json(path)
    else:
        raise ValueError(f"Unsupported output format {suffix!r}: use .csv, .xlsx or .json.")


@app.command()
def search(
    name: Annotated[str, typer.Argument(help="Part of the company name (case-insensitive).")],
    country: Annotated[str | None, typer.Option("--country", "-c", help="ISO country code, e.g. FR.")] = None,
) -> None:
    """Find companies and their LEI."""
    with _friendly_errors(), err.status("Searching filings.xbrl.org…"):
        matches = XbrlFilingsClient().search_entities(name, country=country)
    if not matches:
        err.print(f"No company matches {name!r}.")
        raise typer.Exit(1)
    table = Table(header_style="bold")
    table.add_column("Company")
    table.add_column("LEI")
    for m in sorted(matches, key=lambda m: m["name"].casefold()):
        table.add_row(m["name"], m["lei"])
    out.print(table)


@app.command()
def show(
    company: Annotated[str, typer.Argument(help="Company name or LEI, e.g. vinci.")],
    statement: Annotated[
        StatementChoice, typer.Option("--statement", "-s", help="Which statement to show.")
    ] = StatementChoice.income,
    years: Annotated[int, typer.Option("--years", "-y", min=1, help="Number of fiscal years.")] = 3,
    country: Annotated[str | None, typer.Option("--country", "-c", help="ISO country code.")] = None,
    output: Annotated[
        Path | None,
        typer.Option(
            "--output", "-o", help="Also save to .csv, .xlsx or .json (--statement all: .xlsx only)."
        ),
    ] = None,
) -> None:
    """Show a company's financial statements."""
    with _friendly_errors():
        with err.status(f"Loading {company}…"):
            fin = Company(company, country=country).financials(years=years)
            builders = {
                StatementChoice.income: fin.income_statement,
                StatementChoice.balance: fin.balance_sheet,
                StatementChoice.cash_flow: fin.cash_flow,
            }
            chosen = list(builders.values()) if statement is StatementChoice.all else [builders[statement]]
            stmts = [build() for build in chosen]
            issues = fin.check()
        for stmt in stmts:
            out.print(_statement_table(stmt))
        _print_issues(issues)
        if output is not None:
            if len(stmts) > 1:
                if output.suffix.lower() != ".xlsx":
                    raise ValueError("--statement all can only be saved to an .xlsx file.")
                fin.to_excel(output)
            else:
                _write(output, stmts[0])
            err.print(f"Saved to {output}")


def _print_issues(issues: list[Issue]) -> None:
    if issues:
        err.print("[bold yellow]Data quality warnings[/] (values are shown as published):")
        for issue in issues:
            err.print(f"  [yellow]•[/] {issue}", highlight=False)


@app.command()
def check(
    company: Annotated[str, typer.Argument(help="Company name or LEI.")],
    years: Annotated[int, typer.Option("--years", "-y", min=1, help="Number of fiscal years.")] = 3,
    country: Annotated[str | None, typer.Option("--country", "-c", help="ISO country code.")] = None,
) -> None:
    """Check a company's published data: accounting identities, signs, missing years.

    Exits with code 3 when a problem is found, so it can be used in scripts.
    """
    with _friendly_errors(), err.status(f"Checking {company}…"):
        target = Company(company, country=country)
        issues = target.financials(years=years).check()
    if not issues:
        out.print(f"[green]✓[/] {target.name}: no inconsistency found.")
        return
    _print_issues(issues)
    raise typer.Exit(3)


@app.command("compare")
def compare_cmd(
    companies: Annotated[list[str], typer.Argument(help="Company names or LEIs.")],
    metric: Annotated[
        str, typer.Option("--metric", "-m", help="Line item, e.g. revenue (see `eurofin items`).")
    ],
    years: Annotated[int, typer.Option("--years", "-y", min=1, help="Fiscal years per company.")] = 3,
    output: Annotated[Path | None, typer.Option("--output", "-o", help="Also save to .csv or .xlsx.")] = None,
) -> None:
    """Compare one line item across companies."""
    with _friendly_errors():
        item = get_item(metric)
        with err.status("Loading companies…"):
            table = compare(companies, item.name, years=years)
        unit = "per share" if item.per_share else "millions"
        out.print(
            _render(f"{item.label} ({unit})", table, set(table.index) if item.per_share else set(), "company")
        )
        if output is not None:
            suffix = output.suffix.lower()
            if suffix == ".csv":
                table.to_csv(output)
            elif suffix == ".xlsx":
                table.to_excel(output)
            else:
                raise ValueError(f"Unsupported output format {suffix!r}: use .csv or .xlsx.")
            err.print(f"Saved to {output}")


@app.command()
def items(
    statement: Annotated[StatementChoice, typer.Option("--statement", "-s", help="Filter by statement.")] = (
        StatementChoice.all
    ),
) -> None:
    """List the line items (metrics) and the IFRS concepts they map to."""
    kind = {"income": "income", "balance": "balance", "cash-flow": "cash_flow", "all": None}[statement.value]
    table = Table(header_style="bold", show_lines=True)
    table.add_column("item", no_wrap=True)
    table.add_column("statement", no_wrap=True)
    table.add_column("label")
    table.add_column("IFRS concepts (ifrs-full:)", overflow="fold")
    for item in LINE_ITEMS:
        if kind is None or item.statement == kind:
            concepts = "\n".join(c.removeprefix("ifrs-full:") for c in item.concepts)
            table.add_row(item.name, item.statement, item.label, concepts)
    out.print(table)


@app.command()
def mcp() -> None:
    """Start the MCP server (stdio), for Claude Desktop or any MCP client."""
    from eurofin.mcp_server import run

    run()


if __name__ == "__main__":  # pragma: no cover
    app()
