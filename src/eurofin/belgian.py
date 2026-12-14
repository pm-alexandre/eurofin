"""Belgian companies, from the annual accounts filed with the National Bank of Belgium.

Looked up by enterprise number, always with an explicit country like every national number other
than a SIREN: ``BelgianCompany("0403170701")``, ``open_company("BE:0403.170.701")`` or, on the
command line, ``eurofin show BE:0403170701``. No account or key is needed.

The Central Balance Sheet Office publishes every filing; those made in the structured format on
its current platform (from 2022) can be read as figures, by heading code of the Belgian standard
format. Group accounts are published as PDF only: the company's own accounts are read.
"""

from __future__ import annotations

import logging
import math
from collections.abc import Sequence
from datetime import date
from typing import Any

import pandas as pd

from eurofin.checks import Issue
from eurofin.company import Financials, _check_history_args, _describe_span, _history_years
from eurofin.concepts import BE_LINE_ITEMS, FrenchLineItem, StatementKind, belgian_items_for
from eurofin.exceptions import NoFilingsFound
from eurofin.sources.nbb import SITE, BelgianAccounts, BelgianDeposit, NbbClient, normalise_enterprise_number
from eurofin.statements import _DETAIL_COLUMNS, Statement

logger = logging.getLogger(__name__)

COMPANY_BASIS = "statutory accounts of the company itself (Belgian GAAP, National Bank of Belgium)"
_TOLERANCE = 1.0  # figures are filed to the cent; totals agree to the cent in practice

# total = first + sign * second: a ``second`` filed with the wrong sign breaks the identity.
_IDENTITIES = (
    ("9901", "70/76A", "60/66A", -1),
    ("9904", "9903", "67/77", -1),
)
# (label, total, parts): total = sum(parts).
_SUMS = (
    (
        "profit before tax = operating profit + financial income - financial charges",
        "9903",
        ("9901", "75/76B"),
        ("65/66B",),
    ),
    (
        "total assets = formation expenses + fixed assets + current assets",
        "20/58",
        ("20", "21/28", "29/58"),
        (),
    ),
    ("total assets = total liabilities", "20/58", ("10/49",), ()),
    ("total liabilities = equity + provisions + amounts payable", "10/49", ("10/15", "16", "17/49"), ()),
)


def inverted(values: dict[str, float]) -> list[str]:
    """Codes filed with the wrong sign, as their identity proves.

    Charges are filed positive (operating income - operating charges = operating profit). When
    that identity fails but holds with the charge's sign reversed, it was filed negative by
    mistake.

    Example:
        >>> inverted({"70/76A": 100.0, "60/66A": -80.0, "9901": 20.0})
        ['60/66A']
    """
    found = []
    for total, first, second, sign in _IDENTITIES:
        if total in values and first in values and second in values and values[second]:
            filed = abs(values[first] + sign * values[second] - values[total])
            reversed_ = abs(values[first] - sign * values[second] - values[total])
            if filed > _TOLERANCE and reversed_ <= _TOLERANCE:
                found.append(second)
    return found


class BelgianFiling:
    """One set of annual accounts filed with the Central Balance Sheet Office (structured format)."""

    def __init__(self, deposit: BelgianDeposit, client: NbbClient) -> None:
        self.deposit = deposit
        self._client = client
        self._accounts: BelgianAccounts | None = None

    @property
    def accounts(self) -> BelgianAccounts:
        if self._accounts is None:
            self._accounts = self._client.accounts(self.deposit)
        return self._accounts

    @property
    def id(self) -> str:
        """The filing's reference at the Central Balance Sheet Office (e.g. ``2026-00123219``)."""
        return self.deposit.reference or self.deposit.id

    @property
    def fiscal_year(self) -> int:
        end = self.deposit.period_end
        return end.year - 1 if end.month <= 2 else end.year

    @property
    def period_end(self) -> date:
        return self.deposit.period_end

    @property
    def currency(self) -> str:
        return self.accounts.currency

    def __repr__(self) -> str:
        return f"BelgianFiling({self.deposit.number}, {self.fiscal_year}, {self.deposit.reference})"


def _value(item: FrenchLineItem, filing: BelgianFiling) -> dict[str, Any] | None:
    accounts = filing.accounts
    code = item.layouts["be"][0].code
    if code not in accounts.values or code in inverted(accounts.values):
        return None
    raw = accounts.values[code]
    return {
        "item": item.name,
        "fiscal_year": filing.fiscal_year,
        "value": raw * item.sign + 0.0,
        "concept": f"be:{code}",
        "xbrl_value": raw,
        "sign": item.sign,
        "unit": f"iso4217:{accounts.currency}",
        "decimals": 2,
        "period_start": None if item.instant else filing.deposit.period_start,
        "period_end": filing.period_end,
        "filing_id": filing.id,
    }


def build_belgian_statement(
    kind: StatementKind, company: str, filings: Sequence[Any], *, include_empty: bool = False
) -> Statement:
    """Build a statement from Belgian annual accounts (one column per fiscal year).

    Amounts are in the accounts' currency, to the cent, as filed; charges and taxes are shown
    negative. ``details`` keeps the heading code of every figure (``be:9904``).

    Example:
        >>> filings = BelgianCompany("0403170701").annual_accounts(3)  # doctest: +SKIP
        >>> build_belgian_statement("income", "ELECTRABEL", filings)  # doctest: +SKIP
    """
    ordered: list[BelgianFiling] = sorted(filings, key=lambda f: f.fiscal_year)
    items = belgian_items_for(kind)
    records = [rec for item in items for f in ordered if (rec := _value(item, f)) is not None]
    table = pd.DataFrame(index=[i.name for i in items], columns=[f.fiscal_year for f in ordered], dtype=float)
    for rec in records:
        table.loc[rec["item"], rec["fiscal_year"]] = rec["value"]
    if not include_empty:
        table = table.dropna(how="all")
    table.index.name, table.columns.name = "item", "fiscal_year"
    return Statement(kind, company, table, pd.DataFrame(records, columns=_DETAIL_COLUMNS))


class BelgianCompany:
    """A Belgian company, by enterprise number: its annual accounts (National Bank of Belgium).

    Example:
        >>> electrabel = BelgianCompany("0403.170.701")  # doctest: +SKIP
        >>> electrabel.financials().income_statement()  # doctest: +SKIP
    """

    def __init__(self, number: str, *, client: NbbClient | None = None) -> None:
        self.number = normalise_enterprise_number(number)
        self._client = client or NbbClient()
        self._company: dict[str, str] | None = None

    @property
    def name(self) -> str:
        """Registered name."""
        if self._company is None:
            self._company = self._client.company(self.number)
        return self._company.get("name") or f"Enterprise {self.number}"

    @property
    def source_url(self) -> str:
        """The consultation site of the Central Balance Sheet Office."""
        return SITE

    def _by_year(self) -> tuple[dict[int, BelgianDeposit], dict[int, BelgianDeposit]]:
        """(structured filing, PDF-only filing) per fiscal year: the latest filed wins."""
        data: dict[int, BelgianDeposit] = {}
        other: dict[int, BelgianDeposit] = {}
        for deposit in self._client.deposits(self.number):  # oldest first
            end = deposit.period_end
            year = end.year - 1 if end.month <= 2 else end.year
            (data if deposit.has_data else other)[year] = deposit
        return data, other

    def annual_accounts(
        self, count: int | None = None, *, start: int | None = None, end: int | None = None
    ) -> list[BelgianFiling]:
        """Accounts filed in the structured format, one per fiscal year (corrections win), newest first.

        Example:
            >>> [f.fiscal_year for f in BelgianCompany("0403170701").annual_accounts(2)]  # doctest: +SKIP
            [2025, 2024]
        """
        data, _ = self._by_year()
        years = [
            y
            for y in sorted(data, reverse=True)
            if (start is None or y >= start) and (end is None or y <= end)
        ]
        found = [BelgianFiling(data[y], self._client) for y in years]
        return found[:count] if count is not None else found

    def financials(
        self,
        years: int | None = None,
        *,
        start: int | None = None,
        end: int | None = None,
        consolidated: bool = False,
    ) -> Financials:
        """Statements of the most recent fiscal years (3 by default), or of a range.

        Raises:
            NoFilingsFound: No structured accounts for the request, or ``consolidated`` (Belgian
                group accounts are published as PDF only).
        """
        if consolidated:
            raise NoFilingsFound(
                "The National Bank of Belgium publishes group accounts as PDF only: no consolidated "
                f"figures for {self.number}. Its own accounts are read without consolidated=True."
            )
        if years is None and start is None:
            years = 3
        filings = self.annual_accounts(years, start=start, end=end)
        if not filings:
            raise self._none_found(_describe_span(years, start, end))
        expected = None
        if start is not None:
            expected = range(start, (end if end is not None else max(f.fiscal_year for f in filings)) + 1)
        return self._financials(filings, expected)

    def facts(
        self, metric: str, *, start: int | None = None, end: int | None = None, consolidated: bool = False
    ) -> pd.DataFrame:
        """History of one line item over every structured filing.

        Example:
            >>> BelgianCompany("0403170701").facts("net_income")["value"]  # doctest: +SKIP
        """
        _check_history_args(metric, start, end)
        if consolidated:
            return self.financials(consolidated=True).history(metric)  # raises with the reason
        filings = self.annual_accounts(start=start, end=end)
        if not filings:
            raise self._none_found(_describe_span(None, start, end))
        expected = _history_years([f.fiscal_year for f in filings], start, end)
        return self._financials(filings, expected).history(metric)

    def _financials(self, filings: list[BelgianFiling], expected: Sequence[int] | None) -> Financials:
        notes = [issue for f in sorted(filings, key=lambda f: f.fiscal_year) for issue in _issues(f)]
        _, pdf_only = self._by_year()
        years = {f.fiscal_year for f in filings}
        span = range(min(years), max(years) + 1) if expected is None else expected
        for year in span:
            if year not in years and year in pdf_only:
                notes.append(
                    Issue(
                        year,
                        "PDF only",
                        "these accounts were filed as PDF (or before 2022): no figures to read",
                    )
                )
        return Financials(
            self.name,
            filings,
            expected,
            builder=build_belgian_statement,
            notes=notes,
            accounts="statutory",
            basis=COMPANY_BASIS,
        )

    def _none_found(self, span: str) -> NoFilingsFound:
        return NoFilingsFound(
            f"The National Bank of Belgium has no structured annual accounts for {self.number}{span}: "
            "accounts filed as PDF, or filed before 2022, carry no figures to read."
        )

    def __repr__(self) -> str:
        return f"BelgianCompany(number={self.number!r})"


def _issues(filing: BelgianFiling) -> list[Issue]:
    """Inconsistencies of one set of accounts: charges filed negative, totals that do not add up."""
    values, year = filing.accounts.values, filing.fiscal_year
    issues = []
    names = {item.layouts["be"][0].code: item.name for item in BE_LINE_ITEMS}
    bad = inverted(values)
    for code in bad:
        issues.append(
            Issue(
                year,
                "sign",
                f"{names.get(code, code)} ({code}) filed negative ({values[code]:,.2f}) while its subtotal "
                "counts it positive: left empty rather than guessed",
            )
        )
    for label, total, plus, minus in _SUMS:
        if total not in values or not any(c in values for c in plus) or any(c in bad for c in minus):
            continue
        expected = math.fsum(values.get(c, 0.0) for c in plus) - math.fsum(values.get(c, 0.0) for c in minus)
        gap = values[total] - expected
        if abs(gap) > _TOLERANCE:
            issues.append(Issue(year, "identity", f"{label}: off by {gap:,.2f}"))
    return issues
