"""Norwegian companies, from the annual accounts published by the Brønnøysund Register Centre.

Looked up by organisation number, always with an explicit country like every national number
other than a SIREN: ``NorwegianCompany("923609016")``, ``open_company("NO:923609016")`` or, on
the command line, ``eurofin show NO:923609016``. No account or key is needed.

The Register of Company Accounts publishes the key figures of the last three years each company
filed: the company's own accounts and, for a parent company, its group accounts
(``consolidated=True``), in the currency of the accounts.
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
from eurofin.concepts import NO_LINE_ITEMS, FrenchLineItem, StatementKind, norwegian_items_for
from eurofin.exceptions import NoFilingsFound
from eurofin.sources.brreg import SOLE_PROPRIETORSHIP, SOURCE, BrregClient, NorwegianAccounts, normalise_orgnr
from eurofin.statements import _DETAIL_COLUMNS, Statement

logger = logging.getLogger(__name__)

COMPANY_BASIS = "statutory accounts of the company itself (Norwegian annual accounts, Brønnøysund)"
GROUP_BASIS = "consolidated accounts of the group (Norwegian annual accounts, Brønnøysund)"

_PL = "resultatregnskapResultat."
_OPERATING = (
    _PL + "driftsresultat.driftsinntekter.sumDriftsinntekter",
    _PL + "driftsresultat.driftskostnad.sumDriftskostnad",
    _PL + "driftsresultat.driftsresultat",
)
_FINANCIAL = (
    _PL + "finansresultat.finansinntekt.sumFinansinntekter",
    _PL + "finansresultat.finanskostnad.sumFinanskostnad",
    _PL + "finansresultat.nettoFinans",
)
_TAX = (
    _PL + "ordinaertResultatFoerSkattekostnad",
    _PL + "ordinaertResultatSkattekostnad",
    _PL + "aarsresultat",
)
# (total, parts) of the balance sheet: total = sum(parts) within the accounts' rounding.
_BALANCE_IDENTITIES = (
    (
        "total assets = fixed assets + current assets",
        "eiendeler.sumEiendeler",
        ("eiendeler.anleggsmidler.sumAnleggsmidler", "eiendeler.omloepsmidler.sumOmloepsmidler"),
    ),
    (
        "total assets = equity + debt",
        "eiendeler.sumEiendeler",
        ("egenkapitalGjeld.egenkapital.sumEgenkapital", "egenkapitalGjeld.gjeldOversikt.sumGjeld"),
    ),
)


def rounding(values: dict[str, float]) -> float:
    """The unit the accounts were drawn up in: 1, 1,000 or 1,000,000 (all amounts its multiples).

    Example:
        >>> rounding({"a": 17_663_000_000.0, "b": 2_000_000.0}), rounding({"a": 1_234.0})
        (1000000.0, 1.0)
    """
    amounts = [abs(v) for v in values.values() if v]
    for unit in (1_000_000.0, 1_000.0):
        if amounts and all(v % unit == 0 for v in amounts):
            return unit
    return 1.0


def inverted_costs(values: dict[str, float]) -> list[str]:
    """Expense paths filed with the wrong sign, as their identity proves.

    Expenses are published positive (revenue - expenses = result). When that identity fails but
    holds with the expense's sign reversed, the expense was filed negative by mistake.

    Example:
        >>> income, cost, result = _FINANCIAL
        >>> inverted_costs({income: 780.0, cost: -3992.0, result: -3212.0}) == [cost]
        True
    """
    tolerance = 2 * rounding(values)
    found = []
    for income, cost, result in (_OPERATING, _FINANCIAL, _TAX):
        if income in values and cost in values and result in values:
            filed = abs(values[income] - values[cost] - values[result])
            reversed_ = abs(values[income] + values[cost] - values[result])
            if filed > tolerance and reversed_ <= tolerance:
                found.append(cost)
    return found


class NorwegianFiling:
    """One set of annual accounts (company or group) as published by the Brønnøysund Register Centre."""

    def __init__(self, accounts: NorwegianAccounts) -> None:
        self.accounts = accounts

    @property
    def id(self) -> str:
        """The register's id of the accounts."""
        return str(self.accounts.id)

    @property
    def fiscal_year(self) -> int:
        return self.accounts.fiscal_year

    @property
    def period_end(self) -> date:
        return self.accounts.period_end

    @property
    def currency(self) -> str:
        return self.accounts.currency

    def __repr__(self) -> str:
        kind = "group" if self.accounts.consolidated else "company"
        return f"NorwegianFiling({self.accounts.orgnr}, {self.fiscal_year}, {kind})"


def _value(item: FrenchLineItem, filing: NorwegianFiling) -> dict[str, Any] | None:
    accounts = filing.accounts
    path = item.layouts["no"][0].code
    if path not in accounts.values or path in inverted_costs(accounts.values):
        return None
    raw = accounts.values[path]
    decimals = -round(math.log10(rounding(accounts.values)))
    return {
        "item": item.name,
        "fiscal_year": accounts.fiscal_year,
        "value": raw * item.sign + 0.0,
        "concept": f"no:{path}",
        "xbrl_value": raw,
        "sign": item.sign,
        "unit": f"iso4217:{accounts.currency}",
        "decimals": decimals,
        "period_start": None if item.instant else accounts.period_start,
        "period_end": accounts.period_end,
        "filing_id": filing.id,
    }


def build_norwegian_statement(
    kind: StatementKind, company: str, filings: Sequence[Any], *, include_empty: bool = False
) -> Statement:
    """Build a statement from Norwegian annual accounts (one column per fiscal year).

    Amounts are in the accounts' currency, as published; expenses and tax are shown negative.
    ``details`` keeps the path of every figure in the published document
    (``no:resultatregnskapResultat.aarsresultat``).

    Example:
        >>> filings = NorwegianCompany("923609016").annual_accounts(3)  # doctest: +SKIP
        >>> build_norwegian_statement("income", "EQUINOR ASA", filings)  # doctest: +SKIP
    """
    ordered: list[NorwegianFiling] = sorted(filings, key=lambda f: f.fiscal_year)
    items = norwegian_items_for(kind)
    records = [rec for item in items for f in ordered if (rec := _value(item, f)) is not None]
    table = pd.DataFrame(index=[i.name for i in items], columns=[f.fiscal_year for f in ordered], dtype=float)
    for rec in records:
        table.loc[rec["item"], rec["fiscal_year"]] = rec["value"]
    if not include_empty:
        table = table.dropna(how="all")
    table.index.name, table.columns.name = "item", "fiscal_year"
    return Statement(kind, company, table, pd.DataFrame(records, columns=_DETAIL_COLUMNS))


class NorwegianCompany:
    """A Norwegian company, by organisation number: its annual accounts (Brønnøysund Register Centre).

    Example:
        >>> equinor = NorwegianCompany("923609016")  # doctest: +SKIP
        >>> equinor.financials(consolidated=True).income_statement()  # doctest: +SKIP
    """

    def __init__(self, orgnr: str, *, client: BrregClient | None = None) -> None:
        self.orgnr = normalise_orgnr(orgnr)
        self._client = client or BrregClient()
        self._entity: dict[str, str] | None = None
        self._loaded = False

    def _register(self) -> dict[str, str] | None:
        if not self._loaded:
            self._entity, self._loaded = self._client.entity(self.orgnr), True
        return self._entity

    @property
    def name(self) -> str:
        """Registered name (the number for a sole proprietorship, whose name is its owner's)."""
        entity = self._register()
        if entity is None or entity["form"] == SOLE_PROPRIETORSHIP or not entity["name"]:
            return f"Org. nr. {self.orgnr}"
        return entity["name"]

    @property
    def source_url(self) -> str:
        """Where the figures come from."""
        return SOURCE + self.orgnr

    def annual_accounts(
        self,
        count: int | None = None,
        *,
        start: int | None = None,
        end: int | None = None,
        consolidated: bool = False,
    ) -> list[NorwegianFiling]:
        """Accounts, one per fiscal year, newest first (the last three years filed).

        Args:
            count: Maximum number of years.
            start: First fiscal year wanted.
            end: Last fiscal year wanted.
            consolidated: The group accounts of a parent company instead of the company's own.

        Example:
            >>> [f.fiscal_year for f in NorwegianCompany("923609016").annual_accounts(2)]  # doctest: +SKIP
            [2025, 2024]
        """
        by_year: dict[int, NorwegianAccounts] = {}
        for accounts in self._client.accounts(self.orgnr):
            if accounts.consolidated != consolidated:
                continue
            year = accounts.fiscal_year
            if (start is not None and year < start) or (end is not None and year > end):
                continue
            if year not in by_year or accounts.id > by_year[year].id:  # a refiled set replaces the first
                by_year[year] = accounts
        found = [NorwegianFiling(by_year[y]) for y in sorted(by_year, reverse=True)]
        return found[:count] if count is not None else found

    def financials(
        self,
        years: int | None = None,
        *,
        start: int | None = None,
        end: int | None = None,
        consolidated: bool = False,
    ) -> Financials:
        """Statements of the most recent fiscal years (3 by default, the most the register gives).

        Raises:
            NoFilingsFound: No accounts published for the request.
        """
        if years is None and start is None:
            years = 3
        filings = self.annual_accounts(years, start=start, end=end, consolidated=consolidated)
        if not filings:
            raise self._none_found(_describe_span(years, start, end), consolidated)
        expected = None
        if start is not None:
            expected = range(start, (end if end is not None else max(f.fiscal_year for f in filings)) + 1)
        return self._financials(filings, expected, consolidated)

    def facts(
        self, metric: str, *, start: int | None = None, end: int | None = None, consolidated: bool = False
    ) -> pd.DataFrame:
        """History of one line item over the years published (the last three filed).

        Example:
            >>> NorwegianCompany("923609016").facts("net_income")["value"]  # doctest: +SKIP
        """
        _check_history_args(metric, start, end)
        filings = self.annual_accounts(start=start, end=end, consolidated=consolidated)
        if not filings:
            raise self._none_found(_describe_span(None, start, end), consolidated)
        expected = _history_years([f.fiscal_year for f in filings], start, end)
        return self._financials(filings, expected, consolidated).history(metric)

    def _financials(
        self, filings: list[NorwegianFiling], expected: Sequence[int] | None, consolidated: bool
    ) -> Financials:
        return Financials(
            self.name,
            filings,
            expected,
            builder=build_norwegian_statement,
            notes=[issue for f in sorted(filings, key=lambda f: f.fiscal_year) for issue in _issues(f)],
            accounts="consolidated" if consolidated else "statutory",
            basis=GROUP_BASIS if consolidated else COMPANY_BASIS,
        )

    def _none_found(self, span: str, consolidated: bool) -> NoFilingsFound:
        if consolidated and self.annual_accounts():
            return NoFilingsFound(
                f"{self.name} files no group accounts{span}: only its own accounts are published "
                "(without consolidated=True)."
            )
        return NoFilingsFound(
            f"The Register of Company Accounts publishes no annual accounts for {self.orgnr}{span}: "
            "only the last three years filed are published, and sole proprietorships, most "
            "partnerships and foundations below the thresholds file none."
        )

    def __repr__(self) -> str:
        return f"NorwegianCompany(orgnr={self.orgnr!r})"


def _issues(filing: NorwegianFiling) -> list[Issue]:
    """Inconsistencies of one set of accounts: expenses filed negative, broken identities."""
    values, year = filing.accounts.values, filing.fiscal_year
    issues = []
    names = {item.layouts["no"][0].code: item.name for item in NO_LINE_ITEMS}
    for path in inverted_costs(values):
        issues.append(
            Issue(
                year,
                "sign",
                f"{names.get(path, path)} filed negative ({values[path]:,.0f}) while its subtotal counts it "
                "positive: left empty rather than guessed",
            )
        )
    tolerance = 2 * rounding(values)
    for label, total, parts in _BALANCE_IDENTITIES:
        if total in values and all(p in values for p in parts):
            gap = values[total] - math.fsum(values[p] for p in parts)
            if abs(gap) > tolerance:
                issues.append(Issue(year, "identity", f"{label}: off by {gap:,.0f}"))
    pbt, tax, net = _TAX
    if all(p in values for p in _TAX) and tax not in inverted_costs(values):
        gap = values[pbt] - values[tax] - values[net]
        if abs(gap) > tolerance:  # extraordinary items or minority interests may explain it
            issues.append(
                Issue(year, "identity", f"profit for the year = profit before tax - tax: off by {gap:,.0f}")
            )
    return issues
