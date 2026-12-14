"""Romanian companies, from the key figures of the annual accounts ANAF publishes.

Looked up by fiscal code (CUI), always with an explicit country like every national number
other than a SIREN: ``RomanianCompany("160796")``, ``open_company("RO:160796")`` or, on the
command line, ``eurofin show RO:160796``. No account or key is needed.

Every Romanian company files annual accounts with the tax administration; ANAF publishes about
twenty indicators of each, from fiscal year 2019 through its web service: net turnover, total
income and expenses, gross and net profit; fixed and current assets, stocks, receivables, cash,
debts, provisions and equity. These are the company's own accounts (individual statements).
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
from eurofin.concepts import FrenchLineItem, StatementKind, romanian_items_for
from eurofin.exceptions import NoFilingsFound
from eurofin.sources.anaf import FIRST_YEAR, SOURCE, AnafClient, RomanianAccounts, normalise_cui
from eurofin.statements import _DETAIL_COLUMNS, Statement

logger = logging.getLogger(__name__)

BASIS_LABEL = "statutory accounts of the company itself (Romanian annual accounts, ANAF key figures)"


class RomanianFiling:
    """One fiscal year of a company's accounts, as published by ANAF."""

    def __init__(self, accounts: RomanianAccounts) -> None:
        self.accounts = accounts

    @property
    def id(self) -> str:
        """``<CUI>-<year>``: ANAF publishes one set of figures per company and year."""
        return f"{self.accounts.cui}-{self.accounts.year}"

    @property
    def fiscal_year(self) -> int:
        return self.accounts.year

    @property
    def period_end(self) -> date:
        return self.accounts.period_end

    @property
    def employees(self) -> float | None:
        """Average number of employees in the year (indicator I20), if published."""
        return self.accounts.indicators.get("I20")

    def __repr__(self) -> str:
        return f"RomanianFiling({self.accounts.cui}, {self.accounts.year})"


def _value(item: FrenchLineItem, filing: RomanianFiling) -> dict[str, Any] | None:
    indicators = filing.accounts.indicators
    reported = [line for line in item.layouts["ro"] if line.code in indicators]
    if not reported:
        return None
    raw = math.fsum(line.factor * indicators[line.code] for line in reported)
    concept = ""
    for i, line in enumerate(reported):
        concept += ("-" if line.factor < 0 else "+" if i else "") + f"ro:{line.code}"
    accounts = filing.accounts
    return {
        "item": item.name,
        "fiscal_year": accounts.year,
        "value": raw * item.sign + 0.0,
        "concept": concept,
        "xbrl_value": raw,
        "sign": item.sign,
        "unit": "iso4217:RON",
        "decimals": 0,
        "period_start": None if item.instant else accounts.period_start,
        "period_end": accounts.period_end,
        "filing_id": filing.id,
    }


def build_romanian_statement(
    kind: StatementKind, company: str, filings: Sequence[Any], *, include_empty: bool = False
) -> Statement:
    """Build a statement from Romanian annual accounts (one column per fiscal year).

    Amounts are in lei (RON) as published; total expenses are shown negative. ``details`` keeps
    the indicators behind every value (``ro:I13``; ``ro:I18-ro:I19`` for profit minus loss).

    Example:
        >>> filings = RomanianCompany("160796").annual_accounts(3)  # doctest: +SKIP
        >>> build_romanian_statement("income", "AUTOMOBILE DACIA SA", filings)  # doctest: +SKIP
    """
    ordered: list[RomanianFiling] = sorted(filings, key=lambda f: f.fiscal_year)
    items = romanian_items_for(kind)
    records = [rec for item in items for f in ordered if (rec := _value(item, f)) is not None]
    table = pd.DataFrame(index=[i.name for i in items], columns=[f.fiscal_year for f in ordered], dtype=float)
    for rec in records:
        table.loc[rec["item"], rec["fiscal_year"]] = rec["value"]
    if not include_empty:
        table = table.dropna(how="all")
    table.index.name, table.columns.name = "item", "fiscal_year"
    return Statement(kind, company, table, pd.DataFrame(records, columns=_DETAIL_COLUMNS))


class RomanianCompany:
    """A Romanian company, by fiscal code (CUI): key figures of its annual accounts (ANAF).

    Each fiscal year is one request to ANAF's web service (one per second at most), cached on
    disk: the first call for a company takes a few seconds.

    Example:
        >>> company = RomanianCompany("160796")  # doctest: +SKIP
        >>> company.financials().income_statement()  # doctest: +SKIP
    """

    def __init__(self, cui: str, *, client: AnafClient | None = None) -> None:
        self.cui = normalise_cui(cui)
        self._client = client or AnafClient()
        self._years: dict[int, RomanianAccounts | None] = {}

    def _accounts(self, year: int) -> RomanianAccounts | None:
        if year not in self._years:
            self._years[year] = self._client.accounts(self.cui, year)
        return self._years[year]

    @property
    def name(self) -> str:
        """Company name, as in its latest accounts (the CUI if ANAF publishes none)."""
        for year in range(self._client.latest_year(), FIRST_YEAR - 1, -1):
            found = self._accounts(year)
            if found is not None and found.name:
                return found.name
        return f"CUI {self.cui}"

    @property
    def source_url(self) -> str:
        """Where the figures come from."""
        return SOURCE

    def annual_accounts(
        self, count: int | None = None, *, start: int | None = None, end: int | None = None
    ) -> list[RomanianFiling]:
        """Accounts, one per fiscal year, newest first (fiscal years from 2019).

        Example:
            >>> [f.fiscal_year for f in RomanianCompany("160796").annual_accounts(2)]  # doctest: +SKIP
        """
        last = min(end if end is not None else self._client.latest_year(), self._client.latest_year())
        first = max(start if start is not None else FIRST_YEAR, FIRST_YEAR)
        found: list[RomanianFiling] = []
        for year in range(last, first - 1, -1):
            accounts = self._accounts(year)
            if accounts is not None:
                found.append(RomanianFiling(accounts))
                if count is not None and len(found) == count:
                    break
        return found

    def financials(
        self, years: int | None = None, *, start: int | None = None, end: int | None = None
    ) -> Financials:
        """Statements of the most recent fiscal years (3 by default), or of a range.

        Raises:
            NoFilingsFound: ANAF publishes no accounts for the request.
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
        """History of one line item over every year ANAF publishes (from 2019).

        Example:
            >>> RomanianCompany("160796").facts("revenue")["value"]  # doctest: +SKIP
        """
        _check_history_args(metric, start, end)
        filings = self.annual_accounts(start=start, end=end)
        if not filings:
            raise self._none_found(_describe_span(None, start, end))
        expected = _history_years([f.fiscal_year for f in filings], start, end)
        return self._financials(filings, expected).history(metric)

    def employees(self, *, start: int | None = None, end: int | None = None) -> pd.Series:
        """Average number of employees per fiscal year (``NaN`` when not published).

        Example:
            >>> RomanianCompany("160796").employees()  # doctest: +SKIP
        """
        filings = self.annual_accounts(start=start, end=end)
        values = {f.fiscal_year: f.employees for f in sorted(filings, key=lambda f: f.fiscal_year)}
        return pd.Series(values, name="employees", dtype=float).rename_axis("fiscal_year")

    def _financials(self, filings: list[RomanianFiling], expected: Sequence[int] | None) -> Financials:
        notes = []
        for f in sorted(filings, key=lambda f: f.fiscal_year):
            i = f.accounts.indicators
            if i.get("I16", 0) and i.get("I17", 0):
                notes.append(Issue(f.fiscal_year, "profit and loss", "both a gross profit and a gross loss"))
            assets = i.get("I1", 0) + i.get("I2", 0) + i.get("I6", 0)
            funding = i.get("I7", 0) + i.get("I8", 0) + i.get("I9", 0) + i.get("I10", 0)
            if abs(assets - funding) > 1:
                notes.append(
                    Issue(
                        f.fiscal_year,
                        "balance",
                        f"total assets ({assets:,.0f}) differ from debts, deferred income, provisions "
                        f"and equity ({funding:,.0f})",
                    )
                )
        return Financials(
            self.name,
            filings,
            expected,
            builder=build_romanian_statement,
            notes=notes,
            accounts="statutory",
            basis=BASIS_LABEL,
        )

    def _none_found(self, span: str) -> NoFilingsFound:
        return NoFilingsFound(
            f"ANAF publishes no annual accounts for CUI {self.cui}{span} (its web service covers fiscal "
            f"years {FIRST_YEAR} onwards; sole traders and non-profits file none)."
        )

    def __repr__(self) -> str:
        return f"RomanianCompany(cui={self.cui!r})"
