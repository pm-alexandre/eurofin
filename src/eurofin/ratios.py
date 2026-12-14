"""Financial ratios computed from the normalised statements.

Every ratio is a fixed formula over normalised line items (see :mod:`eurofin.concepts`), with
the signs of the normalised statements (expenses and cash outflows negative). A ratio is
``NaN`` when one of its inputs is not reported or its denominator is zero: it is never
computed from a substitute line. Balance-sheet amounts are closing values of the same year.

Net debt and gearing are deliberately absent: companies split their borrowings in too many
ways (bonds, commercial paper, other borrowings...) for a sum of normalised lines to be
reliable.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import pandas as pd

from eurofin._display import ratios_html
from eurofin.statements import Statement

AccountsKind = Literal["consolidated", "statutory"]
RatioUnit = Literal["percent", "times", "amount"]
Values = Mapping[str, float]


@dataclass(frozen=True)
class Ratio:
    """One ratio: its formula over normalised items, and the accounts it applies to."""

    name: str
    label: str
    unit: RatioUnit  # "percent": a fraction (0.12 = 12 %); "times": a multiple; "amount": currency
    formula: str  # human-readable, with item names
    inputs: tuple[str, ...]
    compute: Callable[[Values], float]
    accounts: tuple[AccountsKind, ...] = ("consolidated", "statutory")


def _div(a: float, b: float) -> float:
    return a / b if b else math.nan


def _r(
    name: str,
    label: str,
    unit: RatioUnit,
    formula: str,
    inputs: tuple[str, ...],
    compute: Callable[[Values], float],
    *accounts: AccountsKind,
) -> Ratio:
    return Ratio(name, label, unit, formula, inputs, compute, accounts or ("consolidated", "statutory"))


RATIOS: tuple[Ratio, ...] = (
    # --- Profitability ----------------------------------------------------------------
    _r(
        "gross_margin",
        "Gross margin",
        "percent",
        "gross_profit / revenue",
        ("gross_profit", "revenue"),
        lambda v: _div(v["gross_profit"], v["revenue"]),
        "consolidated",
    ),
    _r(
        "operating_margin",
        "Operating margin",
        "percent",
        "operating_income / revenue",
        ("operating_income", "revenue"),
        lambda v: _div(v["operating_income"], v["revenue"]),
    ),
    _r(
        "net_margin",
        "Net margin",
        "percent",
        "net_income / revenue",
        ("net_income", "revenue"),
        lambda v: _div(v["net_income"], v["revenue"]),
    ),
    _r(
        "return_on_equity",
        "Return on equity (group share)",
        "percent",
        "net_income_attributable_to_parent / equity_attributable_to_parent",
        ("net_income_attributable_to_parent", "equity_attributable_to_parent"),
        lambda v: _div(v["net_income_attributable_to_parent"], v["equity_attributable_to_parent"]),
        "consolidated",
    ),
    _r(
        "return_on_equity",
        "Return on equity",
        "percent",
        "net_income / total_equity",
        ("net_income", "total_equity"),
        lambda v: _div(v["net_income"], v["total_equity"]),
        "statutory",  # one legal entity: no non-controlling interests
    ),
    _r(
        "return_on_assets",
        "Return on assets",
        "percent",
        "net_income / total_assets",
        ("net_income", "total_assets"),
        lambda v: _div(v["net_income"], v["total_assets"]),
    ),
    _r(
        "effective_tax_rate",
        "Effective tax rate",
        "percent",
        "-income_tax / profit_before_tax",
        ("income_tax", "profit_before_tax"),
        lambda v: _div(-v["income_tax"], v["profit_before_tax"]),
        "consolidated",
    ),
    # --- Financial structure ------------------------------------------------------------
    _r(
        "current_ratio",
        "Current ratio",
        "times",
        "current_assets / current_liabilities",
        ("current_assets", "current_liabilities"),
        lambda v: _div(v["current_assets"], v["current_liabilities"]),
        "consolidated",
    ),
    _r(
        "equity_ratio",
        "Equity ratio",
        "percent",
        "total_equity / total_assets",
        ("total_equity", "total_assets"),
        lambda v: _div(v["total_equity"], v["total_assets"]),
    ),
    _r(
        "liabilities_to_equity",
        "Liabilities to equity",
        "times",
        "total_liabilities / total_equity",
        ("total_liabilities", "total_equity"),
        lambda v: _div(v["total_liabilities"], v["total_equity"]),
        "consolidated",
    ),
    _r(
        "interest_cover",
        "Interest cover",
        "times",
        "operating_income / -finance_costs",
        ("operating_income", "finance_costs"),
        lambda v: _div(v["operating_income"], -v["finance_costs"]),
        "consolidated",
    ),
    _r(
        "asset_turnover",
        "Asset turnover",
        "times",
        "revenue / total_assets",
        ("revenue", "total_assets"),
        lambda v: _div(v["revenue"], v["total_assets"]),
    ),
    # --- Cash flow ----------------------------------------------------------------------
    _r(
        "free_cash_flow",
        "Free cash flow",
        "amount",
        "operating_cash_flow + capex_ppe + capex_intangibles",
        ("operating_cash_flow", "capex_ppe", "capex_intangibles"),
        lambda v: v["operating_cash_flow"] + v["capex_ppe"] + v["capex_intangibles"],
        "consolidated",
    ),
    _r(
        "free_cash_flow_margin",
        "Free cash flow margin",
        "percent",
        "(operating_cash_flow + capex_ppe + capex_intangibles) / revenue",
        ("operating_cash_flow", "capex_ppe", "capex_intangibles", "revenue"),
        lambda v: _div(v["operating_cash_flow"] + v["capex_ppe"] + v["capex_intangibles"], v["revenue"]),
        "consolidated",
    ),
    _r(
        "capex_to_revenue",
        "Capital expenditure to revenue",
        "percent",
        "-(capex_ppe + capex_intangibles) / revenue",
        ("capex_ppe", "capex_intangibles", "revenue"),
        lambda v: _div(-(v["capex_ppe"] + v["capex_intangibles"]), v["revenue"]),
        "consolidated",
    ),
)


def ratios_for(accounts: AccountsKind) -> list[Ratio]:
    """Ratios that apply to consolidated (listed groups) or statutory (French entity) accounts.

    Example:
        >>> [r.name for r in ratios_for("statutory")][:3]
        ['operating_margin', 'net_margin', 'return_on_equity']
    """
    return [r for r in RATIOS if accounts in r.accounts]


def get_ratio(name: str, accounts: AccountsKind = "consolidated") -> Ratio:
    """Look up a ratio by name.

    Raises:
        ValueError: Unknown ratio, or not available for these accounts.

    Example:
        >>> get_ratio("net_margin").formula
        'net_income / revenue'
    """
    for ratio in ratios_for(accounts):
        if ratio.name == name:
            return ratio
    if any(r.name == name for r in RATIOS):
        raise ValueError(f"Ratio {name!r} is not available for {accounts} accounts.")
    names = sorted({r.name for r in RATIOS})
    raise ValueError(f"Unknown ratio {name!r}. Available ratios: {', '.join(names)}.")


def is_ratio(name: str) -> bool:
    """Whether ``name`` is a ratio (rather than a line item)."""
    return any(r.name == name for r in RATIOS)


class Ratios:
    """Ratios of one company: rows = ratios, columns = fiscal years.

    Percentages are fractions (``0.123`` is 12.3 %); ``formulas`` says how each row is computed,
    ``details`` lists the input values of every ratio and year.
    """

    def __init__(
        self,
        company: str,
        table: pd.DataFrame,
        formulas: pd.DataFrame,
        details: pd.DataFrame,
        currencies: Sequence[str] = (),
    ) -> None:
        self.company = company
        self._table = table
        self.formulas = formulas
        self.details = details
        self.currencies = list(currencies)  # currency of the "amount" ratios (free cash flow)

    def to_df(self) -> pd.DataFrame:
        """Ratios as a DataFrame (a copy): rows = ratios, columns = fiscal years.

        Example:
            >>> Company("Vinci").financials().ratios().to_df()  # doctest: +SKIP
        """
        return self._table.copy()

    def to_csv(self, path: str | Path) -> None:
        """Write the ratios to CSV (fractions, not percentages)."""
        self._table.to_csv(path)

    def to_excel(self, path: str | Path) -> None:
        """Write the ratios, their formulas and their inputs to an Excel workbook."""
        with pd.ExcelWriter(path, engine="openpyxl") as writer:
            self._table.to_excel(writer, sheet_name="ratios", index_label="ratio")
            self.formulas.to_excel(writer, sheet_name="formulas", index=False)
            self.details.to_excel(writer, sheet_name="details", index=False)

    def to_json(self, path: str | Path | None = None) -> str:
        """Ratios as JSON ``{ratio: {year: value}}``; also written to ``path`` if given."""
        text = self._table.T.to_json(indent=2)
        if path is not None:
            Path(path).write_text(text, encoding="utf-8")
        return text

    def __repr__(self) -> str:
        units = dict(zip(self.formulas["ratio"], self.formulas["unit"], strict=True))
        view = self._table.astype(object)
        for name, row in self._table.iterrows():
            view.loc[name] = [format_ratio(float(v), units[str(name)]) for v in row]
        return f"<Ratios {self.company}>\n{view.to_string()}"

    def _repr_html_(self) -> str:
        units = dict(zip(self.formulas["ratio"], self.formulas["unit"], strict=True))
        view = self._table.astype(object)
        for name, row in self._table.iterrows():
            view.loc[name] = [format_ratio(float(v), units[str(name)]) for v in row]
        labels = dict(zip(self.formulas["ratio"], self.formulas["label"], strict=True))
        formulas = dict(zip(self.formulas["ratio"], self.formulas["formula"], strict=True))
        return ratios_html(self.company, self._table, labels, view, formulas)


def format_ratio(value: float, unit: str, divisor: float = 1e6) -> str:
    """Display a ratio value.

    Example:
        >>> format_ratio(0.1234, "percent"), format_ratio(1.5, "times"), format_ratio(2.5e9, "amount")
        ('12.3%', '1.50x', '2,500')
    """
    if math.isnan(value):
        return "—"
    if unit == "percent":
        return f"{value * 100:.1f}%"
    if unit == "times":
        return f"{value:.2f}x"
    return f"{value / divisor:,.0f}"


def compute_ratios(company: str, statements: Sequence[Statement], accounts: AccountsKind) -> Ratios:
    """Compute every ratio of ``accounts`` from a company's normalised statements.

    Example:
        >>> fin = Company("Vinci").financials()  # doctest: +SKIP
        >>> statements = [fin.income_statement(), fin.balance_sheet(), fin.cash_flow()]  # doctest: +SKIP
        >>> compute_ratios("VINCI", statements, "consolidated")  # doctest: +SKIP
    """
    frames = [s.to_df() for s in statements if not s.to_df().empty]
    items = pd.concat(frames) if frames else pd.DataFrame()
    years = sorted({int(y) for f in frames for y in f.columns})
    rows: dict[str, list[float]] = {}
    details = []
    chosen = ratios_for(accounts)
    for ratio in chosen:
        values = []
        for year in years:
            inputs = {name: _item(items, name, year) for name in ratio.inputs}
            value = math.nan if any(math.isnan(v) for v in inputs.values()) else ratio.compute(inputs) + 0.0
            values.append(value)
            details += [
                {"ratio": ratio.name, "fiscal_year": year, "input": name, "value": v}
                for name, v in inputs.items()
            ]
        rows[ratio.name] = values
    table = pd.DataFrame.from_dict(rows, orient="index", columns=years, dtype=float)
    table.index.name = "ratio"
    table.columns.name = "fiscal_year"
    formulas = pd.DataFrame(
        [{"ratio": r.name, "label": r.label, "unit": r.unit, "formula": r.formula} for r in chosen],
        columns=["ratio", "label", "unit", "formula"],
    )
    detail_frame = pd.DataFrame(details, columns=["ratio", "fiscal_year", "input", "value"])
    currencies = sorted({c for s in statements for c in s.currencies})
    return Ratios(company, table, formulas, detail_frame, currencies)


def _item(items: pd.DataFrame, name: str, year: int) -> float:
    if name not in items.index or year not in items.columns:
        return math.nan
    column = items[year]
    return float(column[column.index == name].iloc[0])
