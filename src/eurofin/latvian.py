"""Latvian companies, from the annual reports the Register of Enterprises publishes as open data.

Looked up by registration number (11 digits), always with an explicit country, like every
national number other than a SIREN: ``LatvianCompany("40003032949")``,
``open_company("LV:40003032949")`` or, on the command line, ``eurofin show LV:40003032949``.

The register publishes the figures of every annual report filed electronically, since 2006:
the company's own accounts and, for groups, the consolidated accounts (``consolidated=True``).
Each line is a fixed column, the same for every company (see ``eurofin items --source lv``).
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
from eurofin.concepts import FrenchLineItem, StatementKind, latvian_items_for
from eurofin.exceptions import NoFilingsFound
from eurofin.sources.ur import (
    COMPANY_TYPES,
    CONSOLIDATED_TYPES,
    DATASET,
    SCALES,
    LatvianReport,
    UrClient,
    normalise_regcode,
)
from eurofin.statements import _DETAIL_COLUMNS, Statement

logger = logging.getLogger(__name__)

BASIS_LABEL = "statutory accounts of the company itself (Latvian annual report)"
CONSOLIDATED_BASIS = "consolidated accounts of the group (Latvian annual report)"
_TABLES = {1: "balance", 2: "income", 3: "cash_flow"}
_UNIT_WORD = {"ONES": "", "THOUSANDS": " thousands"}
_CASH_FLOW_TERMS = (
    "cfo_im_net_operating_cash_flow",
    "cfo_dm_net_operating_cash_flow",
    "cfi_net_investing_cash_flow",
    "cff_net_financing_cash_flow",
)


def _tolerance(*amounts: float) -> float:
    """Gap allowed between a total and its parts: rounding, or a slip of 0.1% of the amounts."""
    return max(float(len(amounts)), 0.001 * max((abs(a) for a in amounts), default=0.0))


def cash_flow_status(figures: dict[str, dict[str, Any]]) -> tuple[bool, bool]:
    """Whether a report's cash flow totals, and its published change in cash, can be trusted.

    The reference is the change in cash between the opening and closing balances of the
    statement (or, without them, the published change). The three activity totals are kept when
    they add up to it, the published change in cash when it equals it. About one report in five
    fails: an activity total left at zero, or a sign reversed. Which line is wrong cannot always be
    told, and a sign is never guessed: the lines that fail are left out.

    The effect of exchange rates, which eurofin does not show, is sometimes published with the
    opposite sign (Lidl Latvija, fiscal years 2022 to 2024). The three totals are kept when they
    match the change in cash with that line taken either way: they are shown as published.

    Returns:
        ``(totals_ok, change_ok)``.

    Example:
        >>> flows = {"cfo_im_net_operating_cash_flow": 30, "cfi_net_investing_cash_flow": -20,
        ...          "net_increase": -10, "at_beginning_of_year": 5, "at_end_of_year": 15}
        >>> cash_flow_status({"cash_flow": flows})  # the change in cash has the wrong sign
        (True, False)
    """
    flows = figures.get("cash_flow") or {}
    begin, end, published = (flows.get(k) for k in ("at_beginning_of_year", "at_end_of_year", "net_increase"))
    change = float(end) - float(begin) if begin is not None and end is not None else published
    if change is None:
        return False, False
    terms = [float(flows.get(k) or 0) for k in _CASH_FLOW_TERMS]
    exchange = float(flows.get("effect_of_exchange_rate_change") or 0)
    allowed = _tolerance(*terms, exchange, float(change))
    totals_ok = any(abs(math.fsum([*terms, fx, -float(change)])) <= allowed for fx in (exchange, -exchange))
    change_ok = published is not None and abs(float(published) - float(change)) <= _tolerance(float(change))
    return totals_ok, change_ok


class LatvianFiling:
    """One annual report; its figures are downloaded on first use, then cached."""

    def __init__(self, report: LatvianReport, company: LatvianCompany) -> None:
        self.report = report
        self._company = company

    @property
    def id(self) -> str:
        """Id of the report in the register's open data."""
        return str(self.report.id)

    @property
    def fiscal_year(self) -> int:
        return self.report.fiscal_year

    @property
    def period_end(self) -> date:
        return self.report.period_end

    def figures(self) -> dict[str, dict[str, Any]]:
        """The report's statements: ``{"balance": {column: amount}, "income": ..., ...}``."""
        return self._company._figures(self.report)

    def __repr__(self) -> str:
        return f"LatvianFiling({self.report.regcode}, {self.report.kind}, {self.report.period_end})"


def _value(item: FrenchLineItem, filing: LatvianFiling) -> dict[str, Any] | None:
    figures = filing.figures()
    if item.statement == "cash_flow":
        totals_ok, change_ok = cash_flow_status(figures)
        if not (change_ok if item.name == "net_change_in_cash" else totals_ok):
            return None
    reported = []
    for line in item.layouts["lv"]:
        amount = figures.get(_TABLES[line.page], {}).get(line.code)
        if amount is not None:
            reported.append((line, float(amount)))
    # A blank column is nil in a sum; NaN only when none is filled in.
    if not reported:
        return None
    report = filing.report
    multiplier, decimals = SCALES[report.rounding]
    raw = math.fsum(v * line.factor for line, v in reported)
    return {
        "item": item.name,
        "fiscal_year": report.fiscal_year,
        "value": raw * multiplier * item.sign + 0.0,
        "concept": "+".join(f"lv:{line.code}" for line, _ in reported),
        "xbrl_value": raw,
        "sign": item.sign,
        "unit": f"iso4217:{report.currency}",
        "decimals": decimals,
        "period_start": None if item.instant else report.period_start,
        "period_end": report.period_end,
        "filing_id": filing.id,
    }


def build_latvian_statement(
    kind: StatementKind, company: str, filings: Sequence[Any], *, include_empty: bool = False
) -> Statement:
    """Build a statement from Latvian annual reports (one column per fiscal year).

    Amounts are in full currency units (reports rounded to thousands are scaled back) and
    expenses are shown negative; ``details`` keeps the column behind every value
    (``lv:net_turnover``), the amount as filed, the rounding (``decimals``) and the currency.

    Example:
        >>> filings = LatvianCompany("40003032949").annual_accounts(3)  # doctest: +SKIP
        >>> build_latvian_statement("income", "Latvenergo", filings)  # doctest: +SKIP
    """
    ordered: list[LatvianFiling] = sorted(filings, key=lambda f: f.fiscal_year)
    items = latvian_items_for(kind)
    records = [rec for item in items for f in ordered if (rec := _value(item, f)) is not None]
    table = pd.DataFrame(index=[i.name for i in items], columns=[f.fiscal_year for f in ordered], dtype=float)
    for rec in records:
        table.loc[rec["item"], rec["fiscal_year"]] = rec["value"]
    if not include_empty:
        table = table.dropna(how="all")
    table.index.name, table.columns.name = "item", "fiscal_year"
    return Statement(kind, company, table, pd.DataFrame(records, columns=_DETAIL_COLUMNS))


class LatvianCompany:
    """A Latvian company, by registration number (annual reports, Register of Enterprises).

    Example:
        >>> company = LatvianCompany("40003032949")  # doctest: +SKIP
        >>> company.financials(years=2).income_statement()  # doctest: +SKIP
        >>> company.financials(consolidated=True).balance_sheet()  # doctest: +SKIP
    """

    def __init__(self, regcode: str, *, client: UrClient | None = None) -> None:
        self.regcode = normalise_regcode(regcode)
        self._client = client or UrClient()
        self._record: dict[str, Any] | None = None
        self._reports: list[LatvianReport] | None = None
        self._loaded: dict[int, dict[str, dict[str, Any]]] = {}

    def _register(self) -> dict[str, Any]:
        if self._record is None:
            self._record = self._client.company(self.regcode)
        return self._record

    @property
    def name(self) -> str:
        """Company name, as registered."""
        return str(self._register().get("name") or f"registration number {self.regcode}")

    @property
    def source_url(self) -> str:
        """The open dataset the figures come from."""
        return DATASET

    def _figures(self, report: LatvianReport) -> dict[str, dict[str, Any]]:
        if report.id not in self._loaded:
            # Load every report of the company at once: three requests, whatever the years.
            pending = [r for r in self._all_reports() if r.id not in self._loaded]
            self._loaded.update(self._client.figures(pending))
        return self._loaded.get(report.id, {})

    def _all_reports(self) -> list[LatvianReport]:
        if self._reports is None:
            self._register()  # an unknown number fails here, with a clear message
            self._reports = self._client.reports(self.regcode)
        return self._reports

    def accounts(self, *, consolidated: bool = False) -> list[LatvianFiling]:
        """Every annual report converted into data (oldest first), company or group."""
        kinds = CONSOLIDATED_TYPES if consolidated else COMPANY_TYPES
        return [LatvianFiling(r, self) for r in self._all_reports() if r.kind in kinds]

    def annual_accounts(
        self,
        count: int | None = None,
        *,
        start: int | None = None,
        end: int | None = None,
        consolidated: bool = False,
    ) -> list[LatvianFiling]:
        """Annual reports, one per fiscal year (the latest converted wins), newest first.

        Example:
            >>> [f.fiscal_year for f in LatvianCompany("40003032949").annual_accounts(2)]  # doctest: +SKIP
        """
        by_year = {f.fiscal_year: f for f in self.accounts(consolidated=consolidated)}
        years = [
            y
            for y in sorted(by_year, reverse=True)
            if (start is None or y >= start) and (end is None or y <= end)
        ]
        selected = [by_year[y] for y in years]
        return selected[:count] if count is not None else selected

    def financials(
        self,
        years: int | None = None,
        *,
        start: int | None = None,
        end: int | None = None,
        consolidated: bool = False,
    ) -> Financials:
        """Statements of the most recent fiscal years (3 by default), or of a range.

        Args:
            years: Number of most recent fiscal years.
            start: First fiscal year.
            end: Last fiscal year.
            consolidated: The group's consolidated accounts instead of the company's own.

        Raises:
            NoFilingsFound: No annual report for the request.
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
        """History of one line item across every annual report (data exist from 2006).

        Example:
            >>> LatvianCompany("40003032949").facts("revenue")["value"]  # doctest: +SKIP
        """
        _check_history_args(metric, start, end)
        filings = self.annual_accounts(start=start, end=end, consolidated=consolidated)
        if not filings:
            raise self._none_found(_describe_span(None, start, end), consolidated)
        expected = _history_years([f.fiscal_year for f in filings], start, end)
        return self._financials(filings, expected, consolidated).history(metric)

    def _financials(
        self, filings: list[LatvianFiling], expected: Sequence[int] | None, consolidated: bool
    ) -> Financials:
        notes = []
        for f in sorted(filings, key=lambda f: f.fiscal_year):
            r = f.report
            figures = f.figures()
            if figures.get("cash_flow"):
                totals_ok, change_ok = cash_flow_status(figures)
                if not totals_ok:
                    notes.append(
                        Issue(
                            f.fiscal_year,
                            "cash flow",
                            "the published operating, investing and financing cash flows do not add up "
                            "to the change in cash: left out",
                        )
                    )
                if not change_ok:
                    notes.append(
                        Issue(
                            f.fiscal_year,
                            "cash flow",
                            "the published change in cash differs from the change between the opening "
                            "and closing cash balances: left out",
                        )
                    )
            income = figures.get("income") or {}
            before, tax, net = (
                income.get(k)
                for k in ("income_before_income_taxes", "provision_for_income_taxes", "net_income")
            )
            if before is not None and net is not None:
                after = before - (tax or 0) - (income.get("other_taxes") or 0)
                if abs(after - net) > _tolerance(after, net):
                    notes.append(
                        Issue(
                            f.fiscal_year,
                            "net income",
                            f"the published net income ({net:,}) differs from profit before tax less taxes "
                            f"({after:,}), in {r.currency}{_UNIT_WORD[r.rounding]}: "
                            "both are shown as published",
                        )
                    )
            if r.kind == "BNAGP":
                notes.append(Issue(f.fiscal_year, "non-profit", "annual report of a non-profit organisation"))
            if r.currency != "EUR":
                notes.append(Issue(f.fiscal_year, "currency", f"amounts in {r.currency}, not euros"))
            if r.period_start is not None:
                months = (r.period_end.year - r.period_start.year) * 12 + r.period_end.month
                months -= r.period_start.month - 1
                if months != 12:
                    notes.append(
                        Issue(f.fiscal_year, "duration", f"the fiscal year lasts {months} months, not 12")
                    )
        return Financials(
            self.name,
            filings,
            expected,
            builder=build_latvian_statement,
            notes=notes,
            accounts="consolidated" if consolidated else "statutory",
            basis=CONSOLIDATED_BASIS if consolidated else BASIS_LABEL,
        )

    def _none_found(self, span: str, consolidated: bool) -> NoFilingsFound:
        what = "consolidated annual reports" if consolidated else "annual reports"
        hint = ""
        if not consolidated and self.accounts(consolidated=True):
            hint = " It files consolidated reports: try consolidated=True (--consolidated)."
        return NoFilingsFound(
            f"The Latvian Register of Enterprises publishes no {what} for {self.name} "
            f"(registration number {self.regcode}){span}.{hint}"
        )

    def __repr__(self) -> str:
        return f"LatvianCompany(regcode={self.regcode!r})"
