"""Growth between two fiscal years, as an amount and as a percentage.

Works on what ``compare()``, ``history()`` and ``facts()`` return. The start is the same year for
every company, and nothing is estimated. ``NaN`` stands for a company without a figure for one of
the two years, or whose currency or length of fiscal year changed, and for the percentage of a
figure that starts at zero or below (growth from a loss means nothing).
"""

from __future__ import annotations

import math
from typing import Any

import pandas as pd

from eurofin.charts import currency_of
from eurofin.ratios import RATIOS

COLUMNS = ["start_year", "end_year", "change", "change_pct"]
SAME_LENGTH = 15  # days: 52 or 53 weeks, leap years
_USAGE = "growth() reads the tables returned by compare(), history() and facts()"


def growth(data: pd.DataFrame, *, start: int | None = None, end: int | None = None) -> pd.DataFrame:
    """How much a figure changed since a year.

    Args:
        data: Table returned by :func:`compare`, ``financials().history()`` or ``company.facts()``.
        start: Fiscal year to start from; by default the first full year every company
            reports.
        end: Last fiscal year; by default the last one every company reports.

    Returns:
        For ``compare()``, one row per company; for one company's history, one row per year since
        ``start``. Columns: ``start_year``, ``end_year``, ``change`` (same unit as the figure;
        for a ratio, the difference between the two) and ``change_pct`` (0.32 for +32%; ``NaN``
        for ratios and for figures that start at zero or below).

    Raises:
        ValueError: Not a eurofin table, or no year with a figure for every company.

    Example:
        >>> table = compare(["EE:10054238", "EE:10379733"], "revenue", start=2019)  # doctest: +SKIP
        >>> growth(table, start=2019)  # doctest: +SKIP
    """
    if "metric" not in data.attrs:
        raise ValueError(f"{_USAGE}.")
    one_company = "value" in data.columns
    values = data[["value"]].T.astype(float) if one_company else data.astype(float)
    ratio = any(r.name == data.attrs["metric"] and r.unit != "amount" for r in RATIOS)
    periods: dict[Any, dict[int, int]] = (
        {"value": days_covered(data)} if one_company else data.attrs.get("periods", {})
    )
    first, last = _span(values, start, end, list(periods.values()))
    index: list[Any]
    if one_company:
        codes = {int(year): currency_of([unit]) for year, unit in zip(data.index, data["unit"], strict=True)}
        index = ends = [y for y in (int(str(c)) for c in values.columns) if first <= y <= last]
        figures = values.iloc[0]
        comparable = [codes[y] == codes[first] and _alike(periods["value"], first, y) for y in ends]
        pairs = [(float(figures[first]), float(figures[y])) for y in ends]
    else:
        currencies = data.attrs.get("currencies", {})
        index, ends = list(values.index), [last] * len(values)
        comparable = [
            len(currencies.get(name, [])) < 2 and _alike(periods.get(name, {}), first, last) for name in index
        ]
        pairs = [(float(a), float(b)) for a, b in zip(values[first], values[last], strict=True)]
    changes = [
        _change(before, after, ratio) if same else (math.nan, math.nan)
        for same, (before, after) in zip(comparable, pairs, strict=True)
    ]
    table = pd.DataFrame(
        [(first, year, *change) for year, change in zip(ends, changes, strict=True)],
        index=pd.Index(index, name=data.index.name),
        columns=COLUMNS,
    )
    table.attrs["metric"] = data.attrs["metric"]
    return table


def days_covered(records: pd.DataFrame) -> dict[int, int]:
    """Length in days of each fiscal year, for figures over a period; empty for a balance sheet.

    Example:
        >>> from datetime import date
        >>> row = {"period_start": date(2024, 1, 1), "period_end": date(2024, 12, 31)}
        >>> days_covered(pd.DataFrame([row], index=[2024]))
        {2024: 366}
    """
    lengths = {}
    for year, row in records.iterrows():
        first, last = row["period_start"], row["period_end"]
        if not pd.isna(first) and not pd.isna(last):
            lengths[int(str(year))] = (last - first).days + 1
    return lengths


def _alike(days: dict[int, int], first: int, last: int) -> bool:
    """Whether two fiscal years last about as long: sales of 5 months do not compare with a year's."""
    return first not in days or last not in days or abs(days[first] - days[last]) <= SAME_LENGTH


def _span(
    values: pd.DataFrame, start: int | None, end: int | None, periods: list[dict[int, int]]
) -> tuple[int, int]:
    """The two years compared: those asked for, else the first and last that everyone reports.

    A company often starts with a shorter fiscal year: unless asked for, it is not the start.
    """
    shared = [int(year) for year in values.columns if values[year].notna().all()]
    for year in (start, end):
        if year is not None and year not in values.columns:
            known = ", ".join(str(y) for y in values.columns)
            raise ValueError(f"No figures for {year}: growth can be measured between {known}.")
    shared = [y for y in shared if (start is None or y >= start) and (end is None or y <= end)]
    if not shared and (start is None or end is None):
        raise ValueError("No year with a figure for every company: compare fewer companies or other years.")
    last = shared[-1] if end is None else end
    if start is None:
        full = [y for y in shared if y < last and all(_alike(days, y, last) for days in periods)]
        first = (full or shared)[0]
    else:
        first = start
    if first >= last:
        raise ValueError(f"Growth needs two different years, not {first} and {last}: ask for more years.")
    return first, last


def _change(before: float, after: float, ratio: bool) -> tuple[float, float]:
    """Difference and relative change.

    Example:
        >>> _change(200.0, 250.0, False), _change(-10.0, 5.0, False)
        ((50.0, 0.25), (15.0, nan))
    """
    change = after - before
    return change, math.nan if ratio or math.isnan(change) or before <= 0 else change / before


def signed(text: str, value: float) -> str:
    """``+`` before an increase, as in "+32.0%".

    Example:
        >>> signed("32.0%", 0.32), signed("-5", -5.0)
        ('+32.0%', '-5')
    """
    return f"+{text}" if value > 0 and any(c in "123456789" for c in text) else text
