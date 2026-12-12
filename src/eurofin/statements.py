"""Normalised financial statements built from filings, and their exporters."""

from __future__ import annotations

import json
import math
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pandas as pd

from eurofin.concepts import LineItem, StatementKind, items_for
from eurofin.filing import Filing

_DETAIL_COLUMNS = [
    "item",
    "fiscal_year",
    "value",
    "concept",
    "xbrl_value",
    "sign",
    "unit",
    "decimals",
    "period_start",
    "period_end",
    "filing_id",
]


class Statement:
    """A financial statement: rows are line items, columns are fiscal years.

    Every value keeps its provenance in :attr:`details` (XBRL concept, raw value, unit,
    decimals, period, filing id). Missing items are ``NaN``, never estimated.

    Attributes:
        kind: ``"income"``, ``"balance"`` or ``"cash_flow"``.
        company: Company name.
        details: Long-format DataFrame with one row per (item, fiscal year) found.

    Example:
        >>> stmt = Company("Vinci").financials().income_statement()  # doctest: +SKIP
        >>> stmt.to_df().loc["revenue"]  # doctest: +SKIP
        2023    6.961900e+10
        2024    7.245900e+10
        2025    7.537200e+10
    """

    def __init__(self, kind: StatementKind, company: str, table: pd.DataFrame, details: pd.DataFrame) -> None:
        self.kind = kind
        self.company = company
        self._table = table
        self.details = details

    @property
    def currencies(self) -> list[str]:
        """Currencies of the monetary values (normally a single one).

        Example:
            >>> stmt.currencies  # doctest: +SKIP
            ['EUR']
        """
        units: list[str] = [str(u) for u in self.details["unit"].dropna().unique()]
        return sorted({u.split(":", 1)[1] for u in units if u.startswith("iso4217:") and "/" not in u})

    def to_df(self) -> pd.DataFrame:
        """Return a copy of the statement table (items x fiscal years), in full currency units.

        Example:
            >>> stmt.to_df().columns.tolist()  # doctest: +SKIP
            [2023, 2024, 2025]
        """
        return self._table.copy()

    def to_csv(self, path: str | Path) -> None:
        """Write the statement table to a CSV file.

        Example:
            >>> stmt.to_csv("vinci_income.csv")  # doctest: +SKIP
        """
        self._table.to_csv(path, index_label="item")

    def to_excel(self, path: str | Path) -> None:
        """Write the statement and its provenance details to an Excel workbook (two sheets).

        Example:
            >>> stmt.to_excel("vinci_income.xlsx")  # doctest: +SKIP
        """
        with pd.ExcelWriter(path, engine="openpyxl") as writer:
            self._table.to_excel(writer, sheet_name="statement", index_label="item")
            self.details.to_excel(writer, sheet_name="details", index=False)

    def to_json(self, path: str | Path | None = None) -> str:
        """Serialise the statement and its details to JSON; also write it to ``path`` if given.

        Example:
            >>> payload = json.loads(stmt.to_json())  # doctest: +SKIP
            >>> payload["items"]["revenue"]["2025"]  # doctest: +SKIP
            75372000000.0
        """
        items = {
            str(item): {str(year): _clean(v) for year, v in row.items()}
            for item, row in self._table.iterrows()
        }
        details = [
            {k: _clean(v) for k, v in rec.items()}
            for rec in self.details.astype(object).to_dict(orient="records")
        ]
        payload = {
            "company": self.company,
            "statement": self.kind,
            "currencies": self.currencies,
            "items": items,
            "details": details,
        }
        text = json.dumps(payload, indent=2, default=str)
        if path is not None:
            Path(path).write_text(text, encoding="utf-8")
        return text

    def _display(self) -> tuple[str, pd.DataFrame]:
        """Readable view for printing: amounts in millions, per-share amounts as is."""
        per_share = {i.name for i in items_for(self.kind) if i.per_share}
        currency = "/".join(self.currencies) or "?"
        view = pd.DataFrame(index=self._table.index, columns=self._table.columns, dtype=object)
        for item, row in self._table.iterrows():
            for year, value in row.items():
                if math.isnan(value):
                    view.loc[item, year] = "NaN"
                elif item in per_share:
                    view.loc[item, year] = f"{value:,.2f}"
                else:
                    view.loc[item, year] = f"{value / 1e6:,.0f}"
        unit = f"{currency} millions" + (
            f"; per-share items in {currency}" if per_share & set(view.index) else ""
        )
        return f"{self.company} — {self.kind} ({unit})", view

    def __repr__(self) -> str:
        title, view = self._display()
        return f"<Statement {title}>\n{view.to_string()}"

    def _repr_html_(self) -> str:
        title, view = self._display()
        return f"<p><b>{title}</b></p>{view.to_html()}"


def _clean(value: Any) -> Any:
    """Make a value JSON-friendly (NaN -> None)."""
    if isinstance(value, float) and math.isnan(value):
        return None
    return value


def _lookup(item: LineItem, filing: Filing) -> dict[str, Any] | None:
    for concept in item.concepts:
        fact = filing.fact(concept, instant=item.instant)
        if fact is not None and isinstance(fact.value, float):
            return {
                "item": item.name,
                "fiscal_year": filing.fiscal_year,
                "value": fact.value * item.sign,
                "concept": fact.concept,
                "xbrl_value": fact.value,
                "sign": item.sign,
                "unit": fact.unit,
                "decimals": fact.decimals,
                "period_start": fact.period_start,
                "period_end": fact.period_end,
                "filing_id": filing.id,
            }
    return None


def build_statement(
    kind: StatementKind, company: str, filings: Sequence[Filing], *, include_empty: bool = False
) -> Statement:
    """Build a statement from annual filings, each year taken from its own filing (as reported).

    Args:
        kind: ``"income"``, ``"balance"`` or ``"cash_flow"``.
        company: Company name, for display.
        filings: One filing per fiscal year.
        include_empty: Keep line items with no value in any year (all ``NaN``).

    Returns:
        A :class:`Statement` whose columns are fiscal years in ascending order.

    Example:
        >>> build_statement("balance", "VINCI", company.annual_filings(3))  # doctest: +SKIP
        <Statement balance — VINCI (EUR)> ...
    """
    # One filing per fiscal year (the most recent closing date wins), so columns are unique.
    by_year = {f.fiscal_year: f for f in sorted(filings, key=lambda f: f.period_end)}
    ordered = [by_year[y] for y in sorted(by_year)]
    years = [f.fiscal_year for f in ordered]
    items = items_for(kind)
    records = [rec for item in items for f in ordered if (rec := _lookup(item, f)) is not None]
    details = pd.DataFrame(records, columns=_DETAIL_COLUMNS)

    table = pd.DataFrame(index=[i.name for i in items], columns=years, dtype=float)
    for rec in records:
        table.loc[rec["item"], rec["fiscal_year"]] = rec["value"]
    if not include_empty:
        table = table.dropna(how="all")
    table.index.name = "item"
    table.columns.name = "fiscal_year"
    return Statement(kind, company, table, details)
