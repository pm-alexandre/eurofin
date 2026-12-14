"""Normalised financial statements built from filings, and their exporters."""

from __future__ import annotations

import json
import math
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pandas as pd

from eurofin._display import statement_html, statement_view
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
    LineItem,
    StatementKind,
    french_items_all,
    items_for,
)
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


def scale_to_millions(table: pd.DataFrame, keep: set[str] | None = None) -> pd.DataFrame:
    """Divide amounts by one million, except the rows in ``keep`` (per-share values).

    Example:
        >>> table = pd.DataFrame({2025: [75_372_000_000.0, 8.76]}, index=["revenue", "eps_basic"])
        >>> scale_to_millions(table, {"eps_basic"})[2025].tolist()
        [75372.0, 8.76]
    """
    scaled = table.astype(float).copy()
    rows = [r for r in scaled.index if r not in (keep or set())]
    scaled.loc[rows] = scaled.loc[rows] / 1e6
    return scaled


def table_to_csv(
    table: pd.DataFrame,
    path: str | Path | None,
    *,
    index_label: str,
    decimal: str = ".",
    sep: str | None = None,
) -> str | None:
    """Write a table as CSV for spreadsheets: no ``.0`` on whole numbers, chosen decimal mark.

    The separator defaults to ``";"`` with a ``","`` decimal mark, as Excel expects in most
    European languages. Returns the text when ``path`` is ``None``.

    Example:
        >>> table = pd.DataFrame({2025: [75372.0, 8.76]}, index=["revenue", "eps"])
        >>> print(table_to_csv(table, None, index_label="item", decimal=","))
        item;2025
        revenue;75372
        eps;8,76
        <BLANKLINE>
    """
    if decimal not in {".", ","}:
        raise ValueError(f"decimal must be '.' or ',', not {decimal!r}")
    if sep is None:
        sep = ";" if decimal == "," else ","
    if sep == decimal:
        raise ValueError("the column separator and the decimal mark must differ")
    text: str = table.to_csv(
        None, sep=sep, decimal=decimal, float_format="%.15g", index_label=index_label, lineterminator="\n"
    )
    if path is None:
        return text
    # utf-8-sig: Excel only detects UTF-8 (accents in company names) with a byte-order mark.
    Path(path).write_text(text, encoding="utf-8-sig", newline="")
    return None


def copy_to_clipboard(text: str) -> None:
    """Put text on the system clipboard (Windows, macOS; xclip or xsel on Linux).

    Example:
        >>> copy_to_clipboard("revenue\t75372")  # doctest: +SKIP
    """
    # pandas' bundled clipboard helper: no extra dependency.
    from pandas.io.clipboard import clipboard_set  # type: ignore[attr-defined]

    clipboard_set(text)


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

    def __init__(
        self,
        kind: StatementKind,
        company: str,
        table: pd.DataFrame,
        details: pd.DataFrame,
        *,
        outline: pd.DataFrame | None = None,
    ) -> None:
        self.kind = kind
        self.company = company
        self._table = table
        self.details = details
        # Full statements only: each line's concept, depth and whether it is a heading.
        self.outline = outline

    @property
    def currencies(self) -> list[str]:
        """Currencies of the monetary values (normally a single one).

        Example:
            >>> stmt.currencies  # doctest: +SKIP
            ['EUR']
        """
        units: list[str] = [str(u) for u in self.details["unit"].dropna().unique()]
        return sorted({u.split(":", 1)[1] for u in units if u.startswith("iso4217:") and "/" not in u})

    def to_df(self, *, millions: bool = False) -> pd.DataFrame:
        """Return a copy of the statement table (items x fiscal years).

        Args:
            millions: Amounts in millions instead of full currency units (per-share items,
                such as ``eps_basic``, are never scaled).

        Example:
            >>> stmt.to_df().columns.tolist()  # doctest: +SKIP
            [2023, 2024, 2025]
            >>> stmt.to_df(millions=True).loc["revenue", 2025]  # doctest: +SKIP
            75372.0
        """
        if not millions:
            return self._table.copy()
        return scale_to_millions(self._table, self.per_share_items())

    def to_csv(
        self,
        path: str | Path | None = None,
        *,
        millions: bool = False,
        decimal: str = ".",
        sep: str | None = None,
    ) -> str | None:
        """Write the statement table as CSV, or return it as text when ``path`` is ``None``.

        Args:
            path: Destination file; ``None`` returns the CSV text.
            millions: Amounts in millions (per-share items unchanged).
            decimal: Decimal mark. Use ``","`` for spreadsheets set to French, German, Spanish...
            sep: Column separator; defaults to ``";"`` when ``decimal`` is ``","`` (what Excel
                expects in those languages), ``","`` otherwise.

        Example:
            >>> stmt.to_csv("vinci_income.csv")  # doctest: +SKIP
            >>> stmt.to_csv("vinci_fr.csv", decimal=",", millions=True)  # doctest: +SKIP
        """
        return table_to_csv(self.to_df(millions=millions), path, index_label="item", decimal=decimal, sep=sep)

    def to_clipboard(self, *, millions: bool = False, decimal: str = ".") -> None:
        """Copy the table to the clipboard, ready to paste into Excel or Google Sheets.

        Args:
            millions: Amounts in millions (per-share items unchanged).
            decimal: Decimal mark expected by the spreadsheet (``","`` in French, for instance).

        Example:
            >>> stmt.to_clipboard(millions=True, decimal=",")  # then Ctrl+V in Excel  # doctest: +SKIP
        """
        copy_to_clipboard(
            table_to_csv(self.to_df(millions=millions), None, index_label="item", decimal=decimal, sep="\t")
            or ""
        )

    def to_excel(self, path: str | Path, *, millions: bool = False) -> None:
        """Write the statement and its provenance details to an Excel workbook (two sheets).

        Args:
            path: Destination ``.xlsx`` file.
            millions: Amounts in millions in the ``statement`` sheet; ``details`` stays in full units.

        Example:
            >>> stmt.to_excel("vinci_income.xlsx")  # doctest: +SKIP
        """
        with pd.ExcelWriter(path, engine="openpyxl") as writer:
            self.to_df(millions=millions).to_excel(writer, sheet_name="statement", index_label="item")
            self.details.to_excel(writer, sheet_name="details", index=False)

    def per_share_items(self) -> set[str]:
        """Lines not in a currency (per share amounts, share counts): never scaled to millions."""
        mapped = {i.name for i in items_for(self.kind) if i.per_share}
        units = self.details.dropna(subset=["unit"]) if "unit" in self.details else self.details
        other = {
            str(row["item"])
            for _, row in units.iterrows()
            if not (str(row["unit"]).startswith("iso4217:") and "/" not in str(row["unit"]))
        }
        return mapped | other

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

    def labels(self) -> dict[str, str]:
        """Readable label of each line item (from the source's own items, IFRS or national).

        Example:
            >>> stmt.labels()["revenue"]  # doctest: +SKIP
            'Revenue'
        """
        if self.outline is not None:
            return {str(i): str(i) for i in self._table.index}
        concepts = self.details["concept"].astype(str)
        sources: list[Sequence[Any]] = [
            LINE_ITEMS,
            french_items_all(),
            DK_LINE_ITEMS,
            FI_LINE_ITEMS,
            SK_LINE_ITEMS,
            LV_LINE_ITEMS,
            EE_LINE_ITEMS,
            UK_LINE_ITEMS,
            RO_LINE_ITEMS,
            NO_LINE_ITEMS,
            BE_LINE_ITEMS,
            LU_LINE_ITEMS,
        ]
        primary = next(
            (
                items
                for prefix, items in (
                    ("cerfa:", french_items_all()),
                    ("fsa:", DK_LINE_ITEMS),
                    ("fi_MC:", FI_LINE_ITEMS),
                    ("ruz:", SK_LINE_ITEMS),
                    ("lv:", LV_LINE_ITEMS),
                    ("ee:", EE_LINE_ITEMS),
                    ("uk:", UK_LINE_ITEMS),
                    ("ro:", RO_LINE_ITEMS),
                    ("no:", NO_LINE_ITEMS),
                    ("be:", BE_LINE_ITEMS),
                    ("lu:", LU_LINE_ITEMS),
                )
                if concepts.str.startswith(prefix).any()
            ),
            LINE_ITEMS,
        )
        labels = {i.name: i.label for items in sources for i in items}
        labels.update({i.name: i.label for i in primary})
        return {str(name): labels.get(str(name), str(name)) for name in self._table.index}

    def __repr__(self) -> str:
        title, view = statement_view(self)
        return f"<Statement {title}>\n{view.to_string()}"

    def _repr_html_(self) -> str:
        return statement_html(self)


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
                "value": fact.value * item.sign + 0.0,  # + 0.0: no "-0" for a zero expense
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
    kind: StatementKind,
    company: str,
    filings: Sequence[Filing],
    *,
    include_empty: bool = False,
    items: Sequence[LineItem] | None = None,
) -> Statement:
    """Build a statement from annual filings, each year taken from its own filing (as reported).

    Args:
        kind: ``"income"``, ``"balance"`` or ``"cash_flow"``.
        company: Company name, for display.
        filings: One filing per fiscal year.
        include_empty: Keep line items with no value in any year (all ``NaN``).
        items: Line items to read (default: the IFRS items of :mod:`eurofin.concepts`).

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
    items = tuple(i for i in items if i.statement == kind) if items is not None else items_for(kind)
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
