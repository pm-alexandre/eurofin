"""Finnish companies, from the statements filed digitally with the Finnish Trade Register (PRH).

Looked up by Business ID (Y-tunnus), always with an explicit country, like every national
number other than a SIREN: ``FinnishCompany("0681365-1")``, ``open_company("FI:0681365-1")`` or,
on the command line, ``eurofin show FI:0681365-1``.

Only statements filed digitally (iXBRL, from 2021) are published as data. They are the
statutory accounts of the company itself, under the Finnish Accounting Act: mostly small and
medium-sized companies, since large groups still file PDF reports (listed ones are covered by
their ESEF reports).
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import replace
from typing import Any

import pandas as pd
from pydantic import PrivateAttr

from eurofin.checks import Issue
from eurofin.company import Financials, _check_history_args, _describe_span, _history_years
from eurofin.concepts import FI_COST_CODES, FI_LINE_ITEMS, LineItem, StatementKind
from eurofin.exceptions import NoFilingsFound
from eurofin.filing import Fact, Filing
from eurofin.sources.prh import FinnishReport, PrhClient, load_fact, normalise_business_id
from eurofin.statements import Statement, build_statement

logger = logging.getLogger(__name__)

BASIS_LABEL = "statutory Finnish GAAP accounts of the company itself"


class FinnishFiling(Filing):
    """A digitally filed Finnish statement, read like an ESEF filing (facts loaded on first use)."""

    _report: FinnishReport | None = PrivateAttr(default=None)
    _prh: PrhClient | None = PrivateAttr(default=None)
    _name: str | None = PrivateAttr(default=None)
    _costs: str | None = PrivateAttr(default=None)

    @classmethod
    def from_report(cls, report: FinnishReport, client: PrhClient) -> FinnishFiling:
        filing = cls(
            id=report.key,
            lei=report.business_id,
            period_end=report.period_end,
            country="FI",
            date_added=report.registered.isoformat() if report.registered else None,
            json_url=report.url,
        )
        filing._report, filing._prh = report, client
        return filing

    def facts(self) -> list[Fact]:
        if self._facts is None:
            assert self._report is not None and self._prh is not None
            document = self._prh.load_report(self._report)
            self._name, self._costs = document.get("name"), document.get("costs")
            self._facts = [load_fact(f) for f in document["facts"]]
        return self._facts

    @property
    def cost_convention(self) -> str | None:
        """How expenses are signed: ``"negative"``, ``"positive"`` (as costs) or ``None`` (unknown)."""
        self.facts()
        return self._costs

    def has_costs(self) -> bool:
        """True if the statement reports a non-zero expense, financial item or income tax."""
        return any(f.concept in FI_COST_CODES and f.value and not f.dimensions for f in self.facts())

    def line_items(self) -> tuple[LineItem, ...]:
        """The Finnish line items with the signs of this statement's convention.

        Expense lines are dropped (left ``NaN``) when the convention is unknown: a sign is
        never guessed.
        """
        convention = self.cost_convention
        if convention == "negative":
            return FI_LINE_ITEMS
        if convention == "positive":
            return tuple(
                replace(item, sign=-1) if item.concepts[0] in FI_COST_CODES else item
                for item in FI_LINE_ITEMS
            )
        return tuple(item for item in FI_LINE_ITEMS if item.concepts[0] not in FI_COST_CODES)

    @property
    def company_name(self) -> str | None:
        """Name of the company, as written in the statement."""
        self.facts()
        return self._name


def build_finnish_statement(
    kind: StatementKind, company: str, filings: Sequence[Any], *, include_empty: bool = False
) -> Statement:
    """Build a statement from Finnish statutory accounts, each year with its own sign convention.

    Statements report expenses either negative or as positive costs (see
    :meth:`FinnishFiling.cost_convention`); values are always shown with expenses negative,
    and the details keep the value as reported (``xbrl_value``) and the ``sign`` applied. The
    open data holds no cash flow statement, so ``"cash_flow"`` is empty.

    Example:
        >>> reports = FinnishCompany("0681365-1").annual_accounts(3)  # doctest: +SKIP
        >>> build_finnish_statement("income", "SYKLI", reports)  # doctest: +SKIP
    """
    by_year = {f.fiscal_year: f for f in sorted(filings, key=lambda f: f.period_end)}
    parts = [
        build_statement(kind, company, [f], include_empty=True, items=_items(f)) for f in by_year.values()
    ]
    names = [i.name for i in FI_LINE_ITEMS if i.statement == kind]
    table = pd.DataFrame(index=names, columns=sorted(by_year), dtype=float)
    for part in parts:
        for year, column in part.to_df().items():
            table[year] = column.reindex(names)
    if not include_empty:
        table = table.dropna(how="all")
    table.index.name, table.columns.name = "item", "fiscal_year"
    filled = [p.details for p in parts if not p.details.empty]
    empty = build_statement(kind, company, [], items=FI_LINE_ITEMS).details
    details = pd.concat(filled, ignore_index=True) if filled else empty
    return Statement(kind, company, table, details)


def _items(filing: Any) -> tuple[LineItem, ...]:
    return filing.line_items() if isinstance(filing, FinnishFiling) else FI_LINE_ITEMS


class FinnishCompany:
    """A Finnish company, by Business ID (statements filed digitally with the Trade Register).

    Example:
        >>> sykli = FinnishCompany("0681365-1")  # doctest: +SKIP
        >>> sykli.financials(years=2).income_statement()  # doctest: +SKIP
    """

    def __init__(self, business_id: str, *, client: PrhClient | None = None) -> None:
        self.business_id = normalise_business_id(business_id)
        self._client = client or PrhClient()
        self._filings: list[FinnishFiling] | None = None

    @property
    def name(self) -> str:
        """Company name, as written in its latest statement."""
        filings = self.accounts()
        return (filings[-1].company_name if filings else None) or f"Business ID {self.business_id}"

    @property
    def source_url(self) -> str:
        """Public page of the company in the Finnish business information system."""
        return f"https://tietopalvelu.ytj.fi/yritys/{self.business_id}"

    def accounts(self) -> list[FinnishFiling]:
        """Every digitally filed statement, oldest first."""
        if self._filings is None:
            reports = self._client.list_reports(self.business_id)
            self._filings = [FinnishFiling.from_report(r, self._client) for r in reports]
        return list(self._filings)

    def annual_accounts(
        self, count: int | None = None, *, start: int | None = None, end: int | None = None
    ) -> list[FinnishFiling]:
        """Statements, one per fiscal year, newest first.

        Example:
            >>> [f.fiscal_year for f in FinnishCompany("0681365-1").annual_accounts(2)]  # doctest: +SKIP
            [2025, 2024]
        """
        by_year = {f.fiscal_year: f for f in self.accounts()}  # the latest closing date of a year wins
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
            NoFilingsFound: No digitally filed statement for the request.
        """
        if years is None and start is None:
            years = 3
        filings = self.annual_accounts(years, start=start, end=end)
        if not filings:
            raise self._no_reports(_describe_span(years, start, end))
        expected = None
        if start is not None:
            expected = range(start, (end if end is not None else max(f.fiscal_year for f in filings)) + 1)
        return self._financials(filings, expected)

    def facts(self, metric: str, *, start: int | None = None, end: int | None = None) -> pd.DataFrame:
        """History of one line item across every digitally filed statement (from 2021).

        Example:
            >>> FinnishCompany("0681365-1").facts("revenue")["value"]  # doctest: +SKIP
        """
        _check_history_args(metric, start, end)
        filings = self.annual_accounts(start=start, end=end)
        if not filings:
            raise self._no_reports(_describe_span(None, start, end))
        expected = _history_years([f.fiscal_year for f in filings], start, end)
        return self._financials(filings, expected).history(metric)

    def _financials(self, filings: list[FinnishFiling], expected: Sequence[int] | None) -> Financials:
        notes = [
            Issue(
                f.fiscal_year,
                "expense signs unknown",
                "the statement's subtotals do not say whether expenses are reported negative or "
                "positive: expense lines are left out",
            )
            for f in filings
            if f.cost_convention is None and f.has_costs()
        ]
        return Financials(
            self.name,
            filings,
            expected,
            builder=build_finnish_statement,
            notes=notes,
            accounts="statutory",
            basis=BASIS_LABEL,
        )

    def _no_reports(self, span: str) -> NoFilingsFound:
        return NoFilingsFound(
            f"The Finnish Trade Register has no digitally filed statement for Business ID "
            f"{self.business_id}{span}. Statements are published as data from 2021, and only "
            "when filed digitally (iXBRL)."
        )

    def __repr__(self) -> str:
        return f"FinnishCompany(business_id={self.business_id!r})"
