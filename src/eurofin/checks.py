"""Consistency checks on statements: accounting identities, signs and missing years.

Companies sometimes publish inconsistent data (a wrong sign, a missing year). eurofin never
corrects reported values; these checks make such problems visible instead.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

import pandas as pd

from eurofin.statements import Statement

# (description, left items, right items): sum(left) must equal sum(right) within rounding.
IDENTITIES: tuple[tuple[str, tuple[str, ...], tuple[str, ...]], ...] = (
    ("total assets = total equity and liabilities", ("total_assets",), ("total_equity_and_liabilities",)),
    (
        "total equity = group share + non-controlling interests",
        ("total_equity",),
        ("equity_attributable_to_parent", "non_controlling_interests"),
    ),
    (
        "net income = group share + non-controlling interests",
        ("net_income",),
        ("net_income_attributable_to_parent", "net_income_attributable_to_nci"),
    ),
    (
        "total assets = current + non-current assets",
        ("total_assets",),
        ("current_assets", "non_current_assets"),
    ),
    (
        "equity and liabilities = equity + current + non-current liabilities",
        ("total_equity_and_liabilities",),
        ("total_equity", "current_liabilities", "non_current_liabilities"),
    ),
    (
        "operating + investing + financing cash flows = change in cash before FX",
        ("net_change_in_cash_before_fx",),
        ("operating_cash_flow", "investing_cash_flow", "financing_cash_flow"),
    ),
)

# Totals that may exceed these subtotals: IAS 1 lets companies present some lines outside them
# (Volvo shows provisions apart from current and non-current liabilities, others assets held for
# sale). Only a total *below* the sum of its subtotals is an inconsistency.
SUBTOTAL_IDENTITIES = frozenset(
    {
        "total assets = current + non-current assets",
        "equity and liabilities = equity + current + non-current liabilities",
    }
)

# With eurofin's sign convention these items are outflows or expenses: never positive.
NON_POSITIVE_ITEMS = ("dividends_paid", "capex_ppe", "capex_intangibles", "lease_payments", "cost_of_sales")
POSITIVE_ITEMS = ("revenue", "total_assets", "total_equity_and_liabilities")


@dataclass(frozen=True, slots=True)
class Issue:
    """A consistency problem found in reported data.

    Attributes:
        fiscal_year: Year concerned, or ``None`` for problems spanning years.
        check: Short name of the failed check.
        message: Human-readable explanation, with amounts.
    """

    fiscal_year: int | None
    check: str
    message: str

    def __str__(self) -> str:
        prefix = f"{self.fiscal_year}: " if self.fiscal_year is not None else ""
        return prefix + self.message


def _tolerance(details: pd.DataFrame, items: Sequence[str], year: int) -> float:
    """Half a rounding unit per term, using the coarsest reported precision (at least 1 unit)."""
    rows = details[details["item"].isin(items) & (details["fiscal_year"] == year)]
    decimals = [
        int(d) for d in rows["decimals"] if d is not None and not (isinstance(d, float) and math.isnan(d))
    ]
    unit = 10.0 ** (-min(decimals)) if decimals else 1.0
    return max(unit, 1.0) * (len(items) + 1) / 2


def check_statements(
    statements: Sequence[Statement], *, expected_years: Sequence[int] | None = None
) -> list[Issue]:
    """Run every check on the statements of one company.

    Args:
        statements: Statements of the same company (typically income, balance and cash flow).
        expected_years: Years that were asked for; those without a report are reported too.

    Returns:
        Issues found, ordered by year; empty if everything is consistent.

    Example:
        >>> fin = Company("Vinci").financials()  # doctest: +SKIP
        >>> check_statements([fin.income_statement(), fin.balance_sheet(), fin.cash_flow()])  # doctest: +SKIP
        []
    """
    if not statements:
        return []
    table = pd.concat([s.to_df() for s in statements if not s.to_df().empty] or [statements[0].to_df()])
    frames = [s.details for s in statements if not s.details.empty]  # e.g. no cash flow in French accounts
    details = pd.concat(frames, ignore_index=True) if frames else statements[0].details
    issues: list[Issue] = []

    years = [int(y) for y in table.columns]
    wanted = set(range(min(years), max(years) + 1)) if years else set()
    wanted |= set(expected_years or ())
    missing = sorted(wanted - set(years))
    if missing:
        issues.append(
            Issue(None, "missing years", f"no annual report available for {', '.join(map(str, missing))}")
        )
    currencies = sorted({c for s in statements for c in s.currencies})
    if len(currencies) > 1:
        issues.append(Issue(None, "currency", f"values in several currencies: {', '.join(currencies)}"))

    for year in years:
        col = table[year] if year in table.columns else pd.Series(dtype=float)
        for description, left, right in IDENTITIES:
            terms = [*left, *right]
            if any(t not in col.index or math.isnan(col[t]) for t in terms):
                continue
            diff = float(col[list(left)].sum() - col[list(right)].sum())
            tolerance = _tolerance(details, terms, year)
            if description in SUBTOTAL_IDENTITIES and diff > 0:
                continue  # lines presented outside the subtotals
            if abs(diff) > tolerance:
                message = f"{description} is off by {diff:,.0f} (as reported by the company)"
                # An error of exactly twice one term means that term was published with the wrong sign.
                flipped = [t for t in terms if abs(abs(diff) - 2 * abs(float(col[t]))) <= tolerance]
                if len(flipped) == 1:
                    message += f"; the sign of {flipped[0]} ({float(col[flipped[0]]):,.0f}) looks inverted"
                issues.append(Issue(year, "identity", message))
        for item in NON_POSITIVE_ITEMS:
            if item in col.index and not math.isnan(col[item]) and col[item] > 0:
                issues.append(
                    Issue(year, "sign", f"{item} is positive ({col[item]:,.0f}); expected an outflow")
                )
        for item in POSITIVE_ITEMS:
            # A nil amount (a dormant company's revenue) is not a sign error; a negative one is.
            if item in col.index and not math.isnan(col[item]) and col[item] < 0:
                issues.append(Issue(year, "sign", f"{item} is negative ({col[item]:,.0f})"))
    return issues
