"""Write docs/assets/lookup/*.json: the accounts shown by the site's "Look up a company" page.

The page runs in the visitor's browser, which cannot read the Estonian and Latvian registers
itself. The docs workflow runs this script before building the site, so the files are never
committed. Every figure is the one ``EstonianCompany(code).financials()`` or
``LatvianCompany(regcode).financials()`` gives: the same report, element and sign.

    uv run python scripts/make_lookup_data.py
    uv run python scripts/make_lookup_data.py --country LV

When a register does not answer, the file already online is kept (``--keep-online``).
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path
from typing import Any

import httpx
import pandas as pd

from eurofin import screener
from eurofin.screener import latvian_table_sql
from eurofin.sources.ariregister import AriregisterClient
from eurofin.sources.ur import UrClient

OUT = Path(__file__).parent.parent / "docs" / "assets" / "lookup"
ONLINE = "https://pm-alexandre.github.io/eurofin/assets/lookup"
METRICS = ("revenue", "net_income", "total_assets", "total_equity")
FIRST_YEAR = 2019  # the first year of the Estonian open data
MIN_REVENUE = 2_000_000  # in one of the last three fiscal years

Table = Callable[[int], pd.DataFrame]


def collect(table: Table, years: list[int]) -> dict[str, dict[str, Any]]:
    """The companies large enough, with their figures in thousands (``None``: not reported).

    A company whose accounts are not all in euros is left out: nothing is converted.
    """
    found: dict[str, dict[str, Any]] = {}
    for position, year in enumerate(years):
        frame = table(year)
        columns = [frame[f"v:{metric}"] for metric in METRICS]
        for row in zip(frame["id"], frame["period_end"], frame["currency"], *columns, strict=True):
            code, end, currency, *values = row
            company = found.setdefault(
                code, {"values": [[None] * len(years) for _ in METRICS], "end": end, "euros": True}
            )
            company["end"] = end
            company["euros"] &= currency == "EUR"
            for series, value in zip(company["values"], values, strict=True):
                if value is not None and not math.isnan(value):
                    series[position] = value
    return {
        code: company
        for code, company in found.items()
        if company["euros"]
        and any(value is not None and value >= MIN_REVENUE for value in company["values"][0][-3:])
    }


def pack(
    companies: dict[str, dict[str, Any]], names: dict[str, str], years: list[int], day: date
) -> dict[str, Any]:
    """The file the page reads: one compact row per company, largest latest revenue first."""

    def latest(code: str) -> float:
        return next((v for v in reversed(companies[code]["values"][0]) if v is not None), 0.0)

    rows = []
    for code in sorted((c for c in companies if c in names), key=lambda c: (-latest(c), c)):
        company = companies[code]
        figures = [[None if v is None else round(v / 1000) for v in series] for series in company["values"]]
        rows.append([code, names[code], company["end"].isoformat(), *figures])
    return {"updated": day.isoformat(), "years": years, "metrics": list(METRICS), "companies": rows}


def estonia(years: list[int]) -> tuple[dict[str, dict[str, Any]], dict[str, str]]:
    client = AriregisterClient()
    items = [screener._item("EE", metric) for metric in METRICS]
    names: dict[str, str] = {}

    def table(year: int) -> pd.DataFrame:
        frame = screener._ee_table(items, year, False, client)
        names.update(zip(frame["id"], frame["company"], strict=True))
        return frame

    return collect(table, years), names


def latvia(years: list[int]) -> tuple[dict[str, dict[str, Any]], dict[str, str]]:
    client = UrClient()
    items = [screener._item("LV", metric) for metric in METRICS]
    # Every year of the companies that were large enough in a recent one: the register does the
    # sorting, so a few thousand rows a year are downloaded instead of 150,000.
    large = " UNION ".join(
        f"SELECT regcode FROM ({_without_page(query)}) y{number}"
        for number, query in enumerate(
            latvian_table_sql(items, year, False, 0, MIN_REVENUE) for year in years[-3:]
        )
    )

    def table(year: int) -> pd.DataFrame:
        query = _without_page(latvian_table_sql(items, year, False, 0))
        rows = client.sql(f"{query} WHERE l.regcode IN ({large}) LIMIT {screener._LV_PAGE}")
        if len(rows) >= screener._LV_PAGE:
            raise ValueError("too many Latvian companies for one answer: raise MIN_REVENUE")
        frame = screener._lv_frame(rows, year)
        for metric in METRICS:
            frame[f"v:{metric}"] = [math.nan if r[metric] is None else float(r[metric]) + 0.0 for r in rows]
        return frame

    companies = collect(table, years)
    names = client.names([code.split(":", 1)[1] for code in companies])
    return companies, {f"LV:{code}": name for code, name in names.items()}


def _without_page(query: str) -> str:
    return query[: query.rindex("ORDER BY l.id LIMIT")]


SOURCES = {"EE": estonia, "LV": latvia}


def write(country: str, years: list[int], today: date, keep_online: bool) -> str:
    path = OUT / f"{country.lower()}.json"
    try:
        companies, names = SOURCES[country](years)
        data = pack(companies, names, years, today)
        if len(data["companies"]) < 1000:
            raise ValueError(f"only {len(data['companies'])} companies: the register looks incomplete")
        text = json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    except Exception as exc:
        if not keep_online:
            raise
        print(f"{country}: {exc!r}. Keeping the file already online.", file=sys.stderr)
        answer = httpx.get(f"{ONLINE}/{path.name}", timeout=60, follow_redirects=True)
        answer.raise_for_status()
        text = answer.text
    path.write_text(text, encoding="utf-8")
    companies_written = len(json.loads(text)["companies"])
    return f"{path.name}: {companies_written} companies, {len(text) / 1e6:.1f} MB"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--country", choices=sorted(SOURCES), action="append")
    parser.add_argument("--keep-online", action="store_true", help="reuse the published file on failure")
    args = parser.parse_args()
    today = date.today()
    years = list(range(FIRST_YEAR, screener.default_year(today) + 1))
    OUT.mkdir(parents=True, exist_ok=True)
    countries = args.country or sorted(SOURCES)
    with ThreadPoolExecutor() as pool:  # the registers are independent: read them side by side
        for line in pool.map(lambda country: write(country, years, today, args.keep_online), countries):
            print(line)


if __name__ == "__main__":
    main()
