"""Write docs/assets/home/data.js: the real figures and countries shown on the home page.

Every number of the home page's live table comes from eurofin itself, with its XBRL concept,
unit, period and report. Run it again after a release or when newer annual reports are out:

    uv run python scripts/make_site_data.py

Reports already in the cache are not downloaded again; pass ``--offline`` to also skip the
search on filings.xbrl.org and use the report ids written below. Exchange rates, only used by
the page's currency choice, are the European Central Bank's daily reference rates.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
from collections import defaultdict
from pathlib import Path
from typing import Any

import httpx

from eurofin import Company
from eurofin.concepts import LINE_ITEMS
from eurofin.countries import COUNTRIES
from eurofin.filing import Filing
from eurofin.sources.xbrl_filings import XbrlFilingsClient
from eurofin.statements import Statement, build_statement

OUT = Path(__file__).parent.parent / "docs" / "assets" / "home" / "data.js"
YEARS = 3
CURRENCIES = ("USD", "GBP", "CHF", "SEK")

# key: name shown, country, LEI, {filing id: closing date}
COMPANIES: dict[str, tuple[str, str, str, dict[str, str]]] = {
    "inditex": (
        "Inditex",
        "Spain",
        "549300TTCXZOGZM2EY83",
        {"26337": "2026-01-31", "26292": "2025-01-31", "13834": "2024-01-31"},
    ),
    "vinci": (
        "Vinci",
        "France",
        "213800WFQ334R8UXUG83",
        {"23793": "2025-12-31", "17110": "2024-12-31", "12530": "2023-12-31"},
    ),
    "volvo": (
        "Volvo",
        "Sweden",
        "549300HGV012CNC8JD22",
        {"27455": "2025-12-31", "18913": "2024-12-31", "14134": "2023-12-31"},
    ),
    "ahold": (
        "Ahold Delhaize",
        "Netherlands",
        "724500C9GNBV20UYRX36",
        {"23719": "2025-12-28", "17058": "2024-12-29", "12476": "2023-12-31"},
    ),
    "stellantis": (
        "Stellantis",
        "Netherlands",
        "549300LKT9PW7ZIBDF31",
        {"23712": "2025-12-31", "17051": "2024-12-31", "12398": "2023-12-31"},
    ),
}
LABELS = {i.name: i.label for i in LINE_ITEMS}
KINDS = ("income", "balance", "cash_flow")


def statement_data(statement: Statement) -> dict[str, Any]:
    """One statement: fiscal years, and for each item its values with their provenance."""
    table, details = statement.to_df(), statement.details
    rows = []
    for item in table.index:
        cells = []
        for year in table.columns:
            value = float(table.loc[item, year])
            if math.isnan(value):
                cells.append(None)
                continue
            fact = details[(details["item"] == item) & (details["fiscal_year"] == year)].iloc[0]
            cells.append({k: _plain(fact[k]) for k in details.columns if k not in {"item", "fiscal_year"}})
        rows.append({"item": str(item), "label": LABELS[str(item)], "cells": cells})
    return {"years": [int(y) for y in table.columns], "rows": rows}


def exchange_rates(companies: dict[str, Any]) -> dict[str, dict[str, float]]:
    """Units of each currency for 1 EUR: "start/end" is a period's average, "end" a closing rate."""
    periods = {
        (cell["period_start"], cell["period_end"])
        for company in companies.values()
        for statement in company["statements"].values()
        for row in statement["rows"]
        for cell in row["cells"]
        if cell
    }
    first = min(start or end for start, end in periods)
    url = f"https://data-api.ecb.europa.eu/service/data/EXR/D.{'+'.join(CURRENCIES)}.EUR.SP00.A"
    params = {"startPeriod": f"{int(first[:4]) - 1}-12-15", "format": "csvdata", "detail": "dataonly"}
    text = httpx.get(url, params=params, timeout=60).raise_for_status().text
    daily: dict[str, dict[str, float]] = defaultdict(dict)
    for row in csv.DictReader(text.splitlines()):
        if row["OBS_VALUE"] not in {"", "NaN"}:
            daily[row["CURRENCY"]][row["TIME_PERIOD"]] = float(row["OBS_VALUE"])
    rates = {}
    for start, end in sorted(periods, key=str):
        rate = {}
        for currency in CURRENCIES:
            days = daily[currency]
            if start:
                values = [v for d, v in days.items() if start <= d <= end]
                rate[currency] = round(sum(values) / len(values), 5)
            else:
                rate[currency] = days[max(d for d in days if d <= end)]  # last rate published
        rates[f"{start}/{end}" if start else end] = rate
    return rates


def _plain(value: Any) -> Any:
    value = value.item() if hasattr(value, "item") else value
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return None
    return value if isinstance(value, (int, float, str, bool)) else str(value)


def offline_statement(kind: Any, lei: str, reports: dict[str, str]) -> Statement:
    client = XbrlFilingsClient()
    filings = [
        Filing.from_api(lei, {"id": i, "period_end": end, "json_url": "/offline.json"}, client)
        for i, end in reports.items()
    ]
    return build_statement(kind, lei, filings)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--offline", action="store_true")
    offline = parser.parse_args().offline
    data = {}
    for key, (name, country, lei, reports) in COMPANIES.items():
        if offline:
            tables = {k: offline_statement(k, lei, reports) for k in KINDS}
        else:
            fin = Company(lei).financials(years=YEARS)
            tables = {
                "income": fin.income_statement(),
                "balance": fin.balance_sheet(),
                "cash_flow": fin.cash_flow(),
            }
        data[key] = {
            "name": name,
            "country": country,
            "statements": {k: statement_data(s) for k, s in tables.items()},
        }
    countries = [
        {"code": c.code, "name": c.name, "listed": c.listed, "registry": c.registry}
        | {"example": c.example, "note": c.note}
        for c in COUNTRIES
    ]
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(
        "// Written by scripts/make_site_data.py: do not edit.\nwindow.EUROFIN = "
        + json.dumps(
            {"companies": data, "countries": countries, "rates": exchange_rates(data)},
            ensure_ascii=False,
            separators=(",", ":"),
        )
        + ";\n",
        encoding="utf-8",
        newline="\n",
    )


if __name__ == "__main__":
    main()
