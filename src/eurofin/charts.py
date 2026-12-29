"""Charts of what ``compare()``, ``history()`` and ``facts()`` return, ready to share.

Needs matplotlib, an optional dependency: ``pip install "eurofin[charts]"``.

A chart shows only published figures: a missing year is a gap, never a zero, axes include zero,
and the footer says whose accounts these are. Amounts in different currencies are refused.
"""

from __future__ import annotations

import math
import re
import textwrap
from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pandas as pd

from eurofin.concepts import metric_info
from eurofin.ratios import RATIOS, format_ratio

if TYPE_CHECKING:
    from matplotlib.axes import Axes
    from matplotlib.figure import Figure

FORMATS = (".png", ".svg", ".pdf")
MAX_SERIES = 8
_PAPER, _INK, _MUTED, _GRID = "#fcfcfb", "#0b0b0b", "#52514e", "#e1e0d9"
# Fixed order: neighbours stay distinct for colour-blind readers.
_COLOURS = ("#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647")
_SYMBOLS = {"EUR": "€", "GBP": "£"}
_USAGE = "chart() draws the tables returned by compare(), history() and facts()"


def currency_of(units: Sequence[Any]) -> list[str]:
    """Currencies named by XBRL units, per-share units included.

    Example:
        >>> currency_of(["iso4217:EUR", "iso4217:EUR/xbrli:shares", None])
        ['EUR']
    """
    texts = [str(u) for u in units if u is not None and not (isinstance(u, float) and math.isnan(u))]
    return sorted({t.split(":", 1)[1].split("/")[0] for t in texts if t.startswith("iso4217:")})


class _Numbers:
    """Writes the values of one chart, all with the same scale."""

    def __init__(self, largest: float, unit: str, currency: str) -> None:
        self.unit = unit  # "amount", "per_share", "percent" or "times"
        self.prefix = _SYMBOLS.get(currency, f"{currency} " if currency else "")
        scales = ((1e10, 1e9, "bn"), (1e6, 1e6, "m"), (1e4, 1e3, "k"), (0.0, 1.0, ""))
        self.divisor, self.suffix = next((d, s) for floor, d, s in scales if largest >= floor)
        self.decimals = 1 if self.suffix and (self.suffix == "bn" or largest / self.divisor < 100) else 0

    def __call__(self, value: float) -> str:
        if self.unit in ("percent", "times"):
            return format_ratio(value, self.unit)
        if self.unit == "per_share":
            text = f"{abs(value):,.2f}"
        else:
            text = f"{abs(value) / self.divisor:,.{self.decimals}f}{self.suffix}"
        negative = value < 0 and any(c in "123456789" for c in text)
        return f"{'-' if negative else ''}{self.prefix}{text}"

    def tick(self, value: float) -> str:
        """An axis label: the value without needless decimals, zero as "0"."""
        if abs(value) < 1e-9:
            return "0"
        text = self(value)
        return re.sub(r"\.0+(?=\D*$)", "", text)


def _series(data: pd.DataFrame) -> tuple[pd.DataFrame, str, list[str], dict[str, str]]:
    """The companies x years table behind ``data``, its metric, currencies and kinds of accounts."""
    attrs = data.attrs
    if "metric" not in attrs:
        raise ValueError(f"{_USAGE}.")
    if "value" in data.columns:  # history() and facts(): one company
        company = str(attrs["company"])
        table = pd.DataFrame({company: data["value"].astype(float)}).T
        return table, attrs["metric"], currency_of(list(data["unit"])), {company: attrs["accounts"]}
    names = [str(n) for n in data.index]
    found = {c for n, codes in attrs["currencies"].items() if n in names for c in codes}
    kinds = {n: k for n, k in attrs["accounts"].items() if n in names}
    return data.astype(float), attrs["metric"], sorted(found), kinds


def _describe(metric: str) -> tuple[str, str]:
    """Label and unit of a line item or ratio."""
    ratio = next((r for r in RATIOS if r.name == metric), None)
    if ratio is not None:
        return ratio.label, str(ratio.unit)
    _, label, _, per_share = metric_info(metric)
    return label, "per_share" if per_share else "amount"


def _footer(metric: str, unit: str, kinds: dict[str, str]) -> str:
    notes = []
    if metric == "revenue":
        notes.append("Sales, not profit.")
    if unit == "amount":
        notes.append("Not adjusted for inflation.")
    own = [n for n, k in kinds.items() if k == "statutory"]
    if not own:
        notes.append("Group accounts.")
    elif len(own) == len(kinds):
        notes.append(
            f"Accounts of {'the company' if len(own) == 1 else 'each company'} itself, not its group."
        )
    else:
        notes.append(f"Not like for like: {', '.join(own)}: the company itself; the others: whole groups.")
    text = textwrap.fill(" ".join(notes), 125)
    return f"{text}\nSource: official annual accounts, read with eurofin."


def _spread(wanted: list[float], gap: float) -> list[float]:
    """Move label positions apart so that neighbours are at least ``gap`` away.

    Example:
        >>> _spread([1.0, 1.0], 2.0)
        [0.0, 2.0]
    """
    order = sorted(range(len(wanted)), key=lambda i: wanted[i])
    groups: list[list[int]] = [[i] for i in order]

    def centre(group: list[int]) -> float:
        return sum(wanted[i] for i in group) / len(group)

    merged = True
    while merged:
        merged = False
        for a in range(len(groups) - 1):
            low, high = groups[a], groups[a + 1]
            if centre(high) - centre(low) < gap * (len(low) + len(high)) / 2 - 1e-9:
                groups[a : a + 2] = [low + high]
                merged = True
                break
    placed = [0.0] * len(wanted)
    for group in groups:
        start = centre(group) - gap * (len(group) - 1) / 2
        for rank, i in enumerate(group):
            placed[i] = start + rank * gap
    return placed


def _columns(ax: Axes, values: pd.Series, number: _Numbers) -> None:
    """One company over time."""
    years = [int(y) for y in values.index]
    known = [(y, float(v)) for y, v in zip(years, values, strict=True) if not math.isnan(v)]
    ax.bar([y for y, _ in known], [v for _, v in known], width=0.62, color=_COLOURS[0])
    for year, value in known:
        up = value >= 0
        ax.annotate(
            number(value),
            (year, value),
            xytext=(0, 5 if up else -5),
            textcoords="offset points",
            ha="center",
            va="bottom" if up else "top",
            fontsize=12 if len(years) <= 10 else 9,
            color=_INK,
        )
    ax.set_xlim(years[0] - 0.6, years[-1] + 0.6)
    ax.set_yticks([])
    _years(ax, years)


def _ranking(ax: Axes, values: pd.Series, number: _Numbers) -> None:
    """Several companies, one year: the largest first."""
    ordered = values.dropna().sort_values(ascending=False)
    ax.barh(range(len(ordered)), ordered.to_numpy(), height=0.6, color=_COLOURS[0])
    for rank, value in enumerate(ordered):
        ax.annotate(
            number(float(value)),
            (float(value), rank),
            xytext=(6 if value >= 0 else -6, 0),
            textcoords="offset points",
            ha="left" if value >= 0 else "right",
            va="center",
            fontsize=13,
            color=_INK,
        )
    names = [textwrap.fill(str(n), 24) for n in ordered.index]
    ax.set_yticks(range(len(ordered)), names, fontsize=12.5, color=_INK)
    ax.invert_yaxis()
    ax.set_xticks([])


def _lines(ax: Axes, table: pd.DataFrame, number: _Numbers, low: float, high: float) -> None:
    """Several companies over time, each named at the end of its line."""
    years = [int(y) for y in table.columns]
    ends: list[tuple[str, int, float]] = []
    for colour, (name, row) in zip(_COLOURS, table.iterrows(), strict=False):
        ax.plot(years, row.to_numpy(), color=colour, lw=2.4, marker="o", ms=7, mec=_PAPER, mew=1.4)
        last = max(year for year, known in zip(years, row.notna(), strict=True) if known)
        short = textwrap.shorten(str(name), 32, placeholder="…")
        when = "" if last == years[-1] else f" ({last})"
        ends.append((f"{short}\n{number(float(row[last]))}{when}", last, float(row[last])))
    heights = _spread([value for _, _, value in ends], (high - low) * 0.105)
    for colour, (text, last, value), height in zip(_COLOURS, ends, heights, strict=False):
        ax.annotate(
            text,
            (last, value),
            xytext=(years[-1] + (years[-1] - years[0]) * 0.045, height),
            textcoords="data",
            va="center",
            fontsize=11.5,
            color=_INK,
            linespacing=1.15,
            annotation_clip=False,
            arrowprops={"arrowstyle": "-", "color": colour, "lw": 1.1, "shrinkA": 1, "shrinkB": 4},
        )
    ax.set_xlim(years[0] - 0.1, years[-1] + 0.02 * len(years))
    ax.yaxis.set_major_formatter(lambda v, _: number.tick(v))
    ax.grid(axis="y", color=_GRID, lw=1)
    ax.set_axisbelow(True)
    _years(ax, years)


def _years(ax: Axes, years: list[int]) -> None:
    step = max(1, math.ceil(len(years) / 12))
    shown = years[::-1][::step][::-1]
    ax.set_xticks(shown, [str(y) for y in shown])


def chart(data: pd.DataFrame, path: str | Path | None = None, *, title: str | None = None) -> Figure:
    """Draw the table returned by ``compare()``, ``history()`` or ``facts()``.

    One company gives columns, several companies give lines, and several companies over a single
    year give a ranking. Needs matplotlib: ``pip install "eurofin[charts]"``.

    Args:
        data: Table returned by :func:`compare`, ``financials().history()`` or ``company.facts()``.
        path: Also save the image there (``.png``, ``.svg`` or ``.pdf``).
        title: Title of the chart; by default the name of the line item or ratio.

    Returns:
        A matplotlib ``Figure``, to adjust or save yourself.

    Raises:
        ImportError: matplotlib is not installed.
        ValueError: Not a eurofin table, nothing to draw, more than 8 companies, or amounts in
            different currencies.

    Example:
        >>> table = compare(["EE:10054238", "EE:10379733"], "revenue", start=2019)  # doctest: +SKIP
        >>> chart(table, "supermarkets.png")  # doctest: +SKIP
    """
    target = Path(path) if path is not None else None
    if target is not None and target.suffix.lower() not in FORMATS:
        raise ValueError(f"Unsupported chart format {target.suffix!r}: use {', '.join(FORMATS)}.")
    try:
        from matplotlib.figure import Figure
    except ImportError as exc:
        raise ImportError('Charts need matplotlib: pip install "eurofin[charts]"') from exc

    table, metric, currencies, kinds = _series(data)
    label, unit = _describe(metric)
    table = table.dropna(how="all")
    if table.empty:
        raise ValueError(f"Nothing to draw: no value for {metric!r}.")
    if len(table) > MAX_SERIES:
        raise ValueError(f"{len(table)} companies are too many for one chart: keep {MAX_SERIES} at most.")
    if unit in ("amount", "per_share") and len(currencies) > 1:
        raise ValueError(
            f"Amounts in different currencies ({', '.join(currencies)}) cannot share an axis: chart "
            "them separately, or compare a ratio such as net_margin."
        )
    found = [int(y) for y in table.columns[table.notna().any()]]
    table = table.reindex(columns=range(min(found), max(found) + 1))  # a missing year is a gap
    low, high = min(0.0, float(table.min().min())), max(0.0, float(table.max().max()))
    number = _Numbers(max(-low, high), unit, currencies[0] if currencies else "")
    span = (high - low) or 1.0

    figure = Figure(figsize=(12, 7.5), dpi=160, facecolor=_PAPER)
    ax = figure.add_subplot(facecolor=_PAPER)
    ranking = len(table) > 1 and len(table.columns) == 1
    lines = len(table) > 1 and not ranking
    left = 0.26 if ranking else 0.09 if lines else 0.04
    figure.subplots_adjust(left=left, right=0.76 if lines else 0.96, top=0.80, bottom=0.17)
    limits = (low - span * 0.09 if low < 0 else 0.0, high + span * 0.09 if high > 0 else 0.0)
    if ranking:
        _ranking(ax, table.iloc[:, 0], number)
        ax.set_xlim(limits[0] - (span * 0.05 if low < 0 else 0), limits[1] + (span * 0.05 if high > 0 else 0))
    elif lines:
        _lines(ax, table, number, *limits)
        ax.set_ylim(*limits)
    else:
        _columns(ax, table.iloc[0], number)
        ax.set_ylim(*limits)
    for spine in ax.spines.values():
        spine.set_visible(False)
    ax.tick_params(length=0, pad=8, labelsize=12.5)
    ax.tick_params(axis="x", labelcolor=_MUTED)
    if low < 0:
        (ax.axvline if ranking else ax.axhline)(0, color=_MUTED, lw=1)

    years = str(found[0]) if len(found) == 1 else f"{min(found)} to {max(found)}"
    one = f"{table.index[0]}, " if len(table) == 1 else ""
    heading = textwrap.shorten(title or label, 75, placeholder="…")
    figure.text(
        0.04, 0.915, heading, fontsize=22 if len(heading) <= 58 else 17, fontweight="bold", color=_INK
    )
    subtitle = f"{one}{years}" if title is None else f"{label}. {one}{years}"
    figure.text(0.04, 0.862, subtitle, fontsize=14, color=_MUTED)
    figure.text(0.04, 0.035, _footer(metric, unit, kinds), fontsize=10.5, color=_MUTED, linespacing=1.5)
    if target is not None:
        figure.savefig(target, facecolor=_PAPER)
    return figure
