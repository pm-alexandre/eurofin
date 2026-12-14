"""Slovak companies, from the financial statements filed with the Register of Financial Statements.

Looked up by IČO (8 digits), always with an explicit country, like every national number other
than a SIREN: ``SlovakCompany("31333532")``, ``open_company("SK:31333532")`` or, on the command
line, ``eurofin show SK:31333532``.

These are the statutory accounts of the company itself under Slovak GAAP, read from the forms
filed with the register (templates "Úč POD" and "Úč MUJ", from 2014). Companies reporting under
IFRS, mostly large ones, file PDF statements that are not published as data: their years are
listed as notes by ``check()``.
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
from eurofin.concepts import FrenchLineItem, StatementKind, slovak_items_for
from eurofin.exceptions import NoFilingsFound
from eurofin.sources.ruz import TEMPLATE_NAMES, WEB, RuzClient, SlovakStatement, normalise_ico
from eurofin.statements import _DETAIL_COLUMNS, Statement

logger = logging.getLogger(__name__)

BASIS_LABEL = "statutory Slovak GAAP accounts of the company itself"
_TABLES = {1: "A", 2: "P", 3: "V"}  # assets (aktíva), equity and liabilities (pasíva), income (výkaz)


class SlovakFiling:
    """One year's statements; the form is downloaded on first use, then cached."""

    def __init__(self, statement: SlovakStatement, client: RuzClient) -> None:
        self.statement = statement
        self._client = client
        self._form: dict[str, Any] | None = None
        self._loaded = False

    @property
    def id(self) -> str:
        """Register id of the statements."""
        return str(self.statement.id)

    @property
    def fiscal_year(self) -> int:
        return self.statement.fiscal_year

    @property
    def period_end(self) -> date:
        return self.statement.period_end

    def form(self) -> dict[str, Any] | None:
        """The Slovak GAAP form (``template``, ``currency``, ``values``), ``None`` for IFRS/PDF only."""
        if not self._loaded:
            self._form, self._loaded = self._client.load_statement(self.statement), True
        return self._form

    def __repr__(self) -> str:
        return f"SlovakFiling({self.statement.ico}, {self.statement.period_end})"


def _value(item: FrenchLineItem, filing: SlovakFiling) -> dict[str, Any] | None:
    form = filing.form()
    if form is None:
        return None
    lines = item.layouts.get(str(form["template"]))
    if not lines:
        return None
    values = form["values"]
    # As on the paper form, a blank cell is nil in a sum; NaN only when none is filled in.
    reported = [(line, values.get(f"{line.page}:{line.code}", [None, None])[0]) for line in lines]
    reported = [(line, v) for line, v in reported if v is not None]
    if not reported:
        return None
    raw = math.fsum(v * line.factor for line, v in reported)
    st = filing.statement
    return {
        "item": item.name,
        "fiscal_year": st.fiscal_year,
        "value": raw * item.sign + 0.0,
        "concept": "+".join(f"ruz:{_TABLES[line.page]}{int(line.code):03d}" for line, _ in reported),
        "xbrl_value": raw,
        "sign": item.sign,
        "unit": f"iso4217:{form['currency']}",
        "decimals": 0,
        "period_start": None if item.instant else st.period_start,
        "period_end": st.period_end,
        "filing_id": filing.id,
    }


def build_slovak_statement(
    kind: StatementKind, company: str, filings: Sequence[Any], *, include_empty: bool = False
) -> Statement:
    """Build a statement from Slovak statutory accounts (one column per fiscal year).

    Expenses are shown negative; ``details`` keeps the form cells behind every value
    (``ruz:V061`` is row 61 of the income statement, ``A`` assets, ``P`` equity and liabilities).
    The forms have no cash flow statement, so ``"cash_flow"`` is empty.

    Example:
        >>> filings = SlovakCompany("31333532").annual_accounts(3)  # doctest: +SKIP
        >>> build_slovak_statement("income", "ESET", filings)  # doctest: +SKIP
    """
    ordered: list[SlovakFiling] = sorted(filings, key=lambda f: f.fiscal_year)
    items = slovak_items_for(kind)
    records = [rec for item in items for f in ordered if (rec := _value(item, f)) is not None]
    table = pd.DataFrame(index=[i.name for i in items], columns=[f.fiscal_year for f in ordered], dtype=float)
    for rec in records:
        table.loc[rec["item"], rec["fiscal_year"]] = rec["value"]
    if not include_empty:
        table = table.dropna(how="all")
    table.index.name, table.columns.name = "item", "fiscal_year"
    return Statement(kind, company, table, pd.DataFrame(records, columns=_DETAIL_COLUMNS))


class SlovakCompany:
    """A Slovak company, by IČO (statements filed with the Register of Financial Statements).

    Example:
        >>> company = SlovakCompany("36421928")  # doctest: +SKIP
        >>> company.financials(years=2).income_statement()  # doctest: +SKIP
    """

    def __init__(self, ico: str, *, client: RuzClient | None = None) -> None:
        self.ico = normalise_ico(ico)
        self._client = client or RuzClient()
        self._entity: dict[str, Any] | None = None
        self._filings: list[SlovakFiling] | None = None

    def _record(self) -> dict[str, Any]:
        if self._entity is None:
            self._entity = self._client.entity(self.ico)
        return self._entity

    @property
    def name(self) -> str:
        """Company name, as registered."""
        return str(self._record().get("nazovUJ") or f"IČO {self.ico}")

    @property
    def source_url(self) -> str:
        """Public page of the company in the register."""
        return f"{WEB}/{self._record().get('id', '')}"

    def accounts(self) -> list[SlovakFiling]:
        """Every annual statement filed (oldest first), whatever its format."""
        if self._filings is None:
            statements = self._client.list_statements(self.ico, self._record())
            self._filings = [SlovakFiling(s, self._client) for s in statements]
        return list(self._filings)

    def annual_accounts(
        self, count: int | None = None, *, start: int | None = None, end: int | None = None
    ) -> list[SlovakFiling]:
        """Statements, one per fiscal year (the latest filed wins), newest first.

        Example:
            >>> [f.fiscal_year for f in SlovakCompany("36421928").annual_accounts(2)]  # doctest: +SKIP
        """
        by_year = {f.fiscal_year: f for f in self.accounts()}
        years = [
            y
            for y in sorted(by_year, reverse=True)
            if (start is None or y >= start) and (end is None or y <= end)
        ]
        selected = [by_year[y] for y in years]
        return selected[:count] if count is not None else selected

    def financials(
        self, years: int | None = None, *, start: int | None = None, end: int | None = None
    ) -> Financials:
        """Statements of the most recent fiscal years (3 by default), or of a range.

        Raises:
            NoFilingsFound: No statements filed for the request.
        """
        if years is None and start is None:
            years = 3
        filings = self.annual_accounts(years, start=start, end=end)
        if not filings:
            raise self._none_found(_describe_span(years, start, end))
        expected = None
        if start is not None:
            expected = range(start, (end if end is not None else max(f.fiscal_year for f in filings)) + 1)
        return self._financials(filings, expected)

    def facts(self, metric: str, *, start: int | None = None, end: int | None = None) -> pd.DataFrame:
        """History of one line item across every statement filed (forms exist from 2014).

        Example:
            >>> SlovakCompany("36421928").facts("revenue")["value"]  # doctest: +SKIP
        """
        _check_history_args(metric, start, end)
        filings = self.annual_accounts(start=start, end=end)
        if not filings:
            raise self._none_found(_describe_span(None, start, end))
        expected = _history_years([f.fiscal_year for f in filings], start, end)
        return self._financials(filings, expected).history(metric)

    def _financials(self, filings: list[SlovakFiling], expected: Sequence[int] | None) -> Financials:
        notes = []
        for f in sorted(filings, key=lambda f: f.fiscal_year):
            form = f.form()
            if form is None:
                notes.append(
                    Issue(
                        f.fiscal_year,
                        "not published as data",
                        "statements filed as a document only (IFRS or not public): no figures",
                    )
                )
            elif form["template"] == 687:
                notes.append(
                    Issue(
                        f.fiscal_year,
                        "micro entity",
                        f"abridged form {TEMPLATE_NAMES[687]}: fewer line items",
                    )
                )
            months = (f.period_end.year - f.statement.period_start.year) * 12 + f.period_end.month
            months -= f.statement.period_start.month - 1
            if months != 12:
                notes.append(
                    Issue(f.fiscal_year, "duration", f"the fiscal year lasts {months} months, not 12")
                )
        return Financials(
            self.name,
            filings,
            expected,
            builder=build_slovak_statement,
            notes=notes,
            accounts="statutory",
            basis=BASIS_LABEL,
        )

    def _none_found(self, span: str) -> NoFilingsFound:
        return NoFilingsFound(
            f"The Slovak Register of Financial Statements has no annual statements for {self.name} "
            f"(IČO {self.ico}){span}."
        )

    def __repr__(self) -> str:
        return f"SlovakCompany(ico={self.ico!r})"
