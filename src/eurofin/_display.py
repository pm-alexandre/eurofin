"""Readable views of statements and ratios: text (``repr``) and HTML (Jupyter notebooks).

Private module: the CLI, :class:`~eurofin.statements.Statement`,
:class:`~eurofin.ratios.Ratios` and :class:`~eurofin.company.Financials` share these helpers.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from html import escape
from typing import TYPE_CHECKING, Any

import pandas as pd

if TYPE_CHECKING:
    from eurofin.checks import Issue
    from eurofin.statements import Statement

_SCALES = ((1e8, 1e6, "millions"), (1e5, 1e3, "thousands"), (0.0, 1.0, ""))
# Subtotals and totals, shown in bold.
TOTALS = frozenset(
    {
        "revenue",
        "gross_profit",
        "gross_result",
        "operating_income",
        "profit_before_tax",
        "profit_before_appropriations_and_tax",
        "net_income",
        "non_current_assets",
        "current_assets",
        "total_assets",
        "total_equity",
        "total_liabilities",
        "total_equity_and_liabilities",
        "operating_cash_flow",
        "investing_cash_flow",
        "financing_cash_flow",
        "net_change_in_cash",
        "net_change_in_cash_before_fx",
    }
)
_STYLE = (
    "<style>"
    ".eurofin-table{border-collapse:collapse;font-variant-numeric:tabular-nums}"
    ".eurofin-table th,.eurofin-table td{padding:2px 10px;border:none}"
    ".eurofin-table thead th{border-bottom:1px solid currentColor;text-align:right}"
    ".eurofin-table td.num{text-align:right;white-space:nowrap}"
    ".eurofin-table td.label{text-align:left}"
    ".eurofin-table tr.total td{font-weight:bold}"
    ".eurofin-table tr.heading td{font-weight:bold;font-style:italic}"
    ".eurofin-table td.neg{color:var(--jp-error-color1,#c62828)}"
    ".eurofin-table td.missing{opacity:.45}"
    ".eurofin-caption{margin:.6em 0 .2em}"
    ".eurofin-note{opacity:.75;font-size:90%}"
    "</style>"
)


def pick_scale(frame: pd.DataFrame, per_share_rows: set[str]) -> tuple[float, str]:
    """Pick millions, thousands or units so that small companies do not show rows of 0 and 1.

    Example:
        >>> pick_scale(pd.DataFrame({2024: [994_267.0]}, index=["revenue"]), set())
        (1000.0, 'thousands')
    """
    amounts = frame.drop(index=[r for r in frame.index if str(r) in per_share_rows])
    largest = float(amounts.abs().max().max()) if amounts.size else 0.0
    if math.isnan(largest):
        largest = 0.0
    return next((divisor, name) for floor, divisor, name in _SCALES if largest >= floor)


def format_amount(value: float, divisor: float, *, per_share: bool = False) -> str:
    """One amount as displayed: scaled, thousands separators, no ``-0``.

    Example:
        >>> format_amount(-1_234_567.0, 1e3), format_amount(8.534, 1e6, per_share=True)
        ('-1,235', '8.53')
    """
    if math.isnan(value):
        return "NaN"
    if per_share:  # per share amounts; share counts (same rows in full statements) need no decimals
        text = f"{value:,.2f}" if abs(value) < 1e4 else f"{value:,.0f}"
    else:
        text = f"{value / divisor:,.0f}"
    return "0" if text.lstrip("-").strip("0.,") == "" else text


def unit_caption(currency: str, scale: str, has_per_share: bool) -> str:
    """``"EUR millions"``, ``"EUR thousands; per-share items in EUR"``, ``"EUR"``..."""
    unit = f"{currency} {scale}".strip()
    return unit + (f"; per-share items in {currency}" if has_per_share else "")


def statement_view(stmt: Statement) -> tuple[str, pd.DataFrame]:
    """Title and formatted table of a statement, for text display."""
    table = stmt.to_df()
    per_share = stmt.per_share_items()
    divisor, scale = pick_scale(table, per_share)
    view = pd.DataFrame(index=table.index, columns=table.columns, dtype=object)
    for item, row in table.iterrows():
        for year, value in row.items():
            view.loc[item, year] = format_amount(float(value), divisor, per_share=str(item) in per_share)
    currency = "/".join(stmt.currencies) or "?"
    unit = unit_caption(currency, scale, bool(per_share & set(map(str, view.index))))
    return f"{stmt.company} — {stmt.kind} ({unit})", view


def _provenance(details: pd.DataFrame) -> dict[tuple[str, int], str]:
    """Hover text per (item, fiscal year): concept, period, unit, value as reported."""
    tips: dict[tuple[str, int], str] = {}
    for rec in details.to_dict("records"):
        start, end = rec.get("period_start"), rec.get("period_end")
        period = f"{start} to {end}" if start is not None and not _isnan(start) else f"at {end}"
        parts = [str(rec["concept"]), period, str(rec.get("unit") or "")]
        if rec.get("decimals") is not None and not _isnan(rec["decimals"]):
            parts.append(f"decimals {int(rec['decimals'])}")
        if rec.get("sign") == -1:
            parts.append(f"reported {rec['xbrl_value']:,} (sign flipped)")
        tips[(str(rec["item"]), int(rec["fiscal_year"]))] = " · ".join(p for p in parts if p)
    return tips


def _isnan(value: Any) -> bool:
    return isinstance(value, float) and math.isnan(value)


def _number_cell(value: float, text: str, tip: str | None = None) -> str:
    classes = "num" + (" missing" if math.isnan(value) else " neg" if value < 0 else "")
    title = f' title="{escape(tip)}"' if tip else ""
    return f'<td class="{classes}"{title}>{escape(text)}</td>'


def _table(header: Sequence[str], rows: Sequence[str]) -> str:
    head = "".join(f"<th>{escape(h)}</th>" for h in header)
    return (
        f'<table class="eurofin-table"><thead><tr>{head}</tr></thead><tbody>{"".join(rows)}</tbody></table>'
    )


def statement_html(stmt: Statement) -> str:
    """The statement as an HTML table: labels, scaled amounts, negatives and totals marked.

    Hovering a value shows its XBRL concept, period and unit.
    """
    table = stmt.to_df()
    per_share = stmt.per_share_items()
    divisor, scale = pick_scale(table, per_share)
    currency = "/".join(stmt.currencies) or "?"
    unit = unit_caption(currency, scale, bool(per_share & set(map(str, table.index))))
    tips = _provenance(stmt.details)
    labels = stmt.labels()
    outline: dict[str, dict[str, Any]] = {}
    if stmt.outline is not None:
        outline = {str(r["item"]): {str(k): v for k, v in r.items()} for r in stmt.outline.to_dict("records")}
    years = [int(y) for y in table.columns]
    rows = []
    for name, values in zip(map(str, table.index), table.to_numpy(dtype=float), strict=True):
        line = outline.get(name)
        indent = f' style="padding-left:{0.4 + 1.2 * int(line["depth"])}em"' if line else ""
        if line and line["abstract"]:
            blanks = "<td></td>" * len(years)
            rows.append(f'<tr class="heading"><td class="label"{indent}>{escape(name)}</td>{blanks}</tr>')
            continue
        concept = str(line["concept"]) if line else name
        css = ' class="total"' if not line and name in TOTALS else ""
        cells = "".join(
            _number_cell(
                float(v), format_amount(float(v), divisor, per_share=name in per_share), tips.get((name, y))
            )
            for y, v in zip(years, values, strict=True)
        )
        label = escape(labels.get(name, name))
        rows.append(f'<tr{css}><td class="label"{indent} title="{escape(concept)}">{label}</td>{cells}</tr>')
    kind = {"income": "Income statement", "balance": "Balance sheet", "cash_flow": "Cash flow"}[stmt.kind]
    caption = f'<p class="eurofin-caption"><b>{escape(stmt.company)}</b> — {kind} ({escape(unit)})</p>'
    if not rows:
        caption = f'<p class="eurofin-caption"><b>{escape(stmt.company)}</b> — {kind}</p>'
        return _STYLE + caption + '<p class="eurofin-note">No line item reported for these years.</p>'
    note = '<p class="eurofin-note">Hover a value to see its XBRL concept, period and unit.</p>'
    return _STYLE + caption + _table(["", *map(str, years)], rows) + note


def ratios_html(
    company: str,
    table: pd.DataFrame,
    labels: Mapping[str, str],
    formatted: pd.DataFrame,
    formulas: Mapping[str, str],
) -> str:
    """Ratios as an HTML table, with each ratio's formula."""
    rows = []
    for name, values, texts in zip(
        map(str, table.index), table.to_numpy(dtype=float), formatted.to_numpy(), strict=True
    ):
        cells = "".join(_number_cell(float(v), str(t)) for v, t in zip(values, texts, strict=True))
        formula = escape(formulas.get(name, ""))
        label = escape(labels.get(name, name))
        rows.append(f'<tr><td class="label">{label}</td>{cells}<td class="eurofin-note">{formula}</td></tr>')
    caption = f'<p class="eurofin-caption"><b>{escape(company)}</b> — Ratios</p>'
    return _STYLE + caption + _table(["", *map(str, table.columns), "formula"], rows)


def issues_html(issues: Sequence[Issue]) -> str:
    """Warnings about the published data, as a short list."""
    if not issues:
        return ""
    items = "".join(f"<li>{escape(str(i))}</li>" for i in issues)
    title = '<p class="eurofin-caption"><b>Notes on the published data</b></p>'
    return f'{title}<ul class="eurofin-note">{items}</ul>'
