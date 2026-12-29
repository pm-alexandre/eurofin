"""Estonian companies, from the annual report figures the e-Business Register publishes as open data.

Looked up by registry code (8 digits), always with an explicit country, like every national
number other than a SIREN: ``EstonianCompany("10238429")``, ``open_company("EE:10238429")`` or,
on the command line, ``eurofin show EE:10238429``.

The register publishes the key figures of every annual report filed since fiscal year 2019 (about
260,000 reports a year): revenue, staff costs, depreciation, operating profit, profit before tax
and net profit; non-current and current assets, cash, total assets, share capital, equity and
liabilities. Group reports give the same figures for the group (``consolidated=True``).
"""

from __future__ import annotations

import logging
import math
from collections.abc import Sequence
from datetime import date
from typing import Any, Literal

import pandas as pd

from eurofin._breakdowns import activity_name, country_name
from eurofin.checks import Issue
from eurofin.company import Financials, _check_history_args, _describe_span, _history_years
from eurofin.concepts import FrenchLineItem, StatementKind, estonian_items_for
from eurofin.exceptions import NoFilingsFound
from eurofin.sources.ariregister import DATASET, AriregisterClient, EstonianReport, normalise_code
from eurofin.statements import _DETAIL_COLUMNS, Statement

logger = logging.getLogger(__name__)

BASIS_LABEL = "statutory accounts of the company itself (Estonian annual report, key figures)"
CONSOLIDATED_BASIS = "consolidated accounts of the group (Estonian annual report, key figures)"
_GROUP_SUFFIX = "Consolidated"
_PDF_GROUP_SUFFIX = " Konsolideeritud"
_NON_PROFIT_FORMS = {"MTÜ", "SA", "KÜ", "AMETÜ", "MPÜ", "TÜH"}
_SALES_COLUMNS = [
    "fiscal_year",
    "code",
    "name",
    "value",
    "share",
    "scope",
    "main",
    "classification",
    "filing_id",
]


class EstonianFiling:
    """One annual report; its figures are read from the register's open data on first use."""

    def __init__(self, report: EstonianReport, company: EstonianCompany, *, consolidated: bool) -> None:
        self.report = report
        self.consolidated = consolidated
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

    def elements(self) -> dict[str, tuple[float, str]]:
        """The report's elements for this basis: ``{element: (value, table)}``, suffix removed."""
        raw = self._company._elements(self.report)
        picked: dict[str, tuple[float, str]] = {}
        for name, found in raw.items():
            if self.consolidated:
                if name.endswith(_GROUP_SUFFIX):
                    picked[name[: -len(_GROUP_SUFFIX)]] = found
                elif name.startswith("pdf:") and name.endswith(_PDF_GROUP_SUFFIX):
                    picked[name[: -len(_PDF_GROUP_SUFFIX)]] = found
            elif not name.endswith(_GROUP_SUFFIX) and not name.endswith(_PDF_GROUP_SUFFIX):
                picked[name] = found
        return picked

    def __repr__(self) -> str:
        kind = "group" if self.consolidated else "company"
        return f"EstonianFiling({self.report.code}, {kind}, {self.report.period_end})"


def _value(item: FrenchLineItem, filing: EstonianFiling) -> dict[str, Any] | None:
    elements = filing.elements()
    for layout in ("ee", "ee-pdf"):
        reported = [
            (line, elements[line.code]) for line in item.layouts.get(layout, ()) if line.code in elements
        ]
        if reported:
            break
    else:
        return None
    report = filing.report
    raw = math.fsum(value for _, (value, _) in reported)
    suffix = _GROUP_SUFFIX if filing.consolidated else ""
    concept = "+".join(
        f"ee:{line.code}{suffix}" if not line.code.startswith("pdf:") else f"ee:{line.code}"
        for line, _ in reported
    )
    return {
        "item": item.name,
        "fiscal_year": report.fiscal_year,
        "value": raw * item.sign + 0.0,
        "concept": concept,
        "xbrl_value": raw,
        "sign": item.sign,
        "unit": "iso4217:EUR",
        "decimals": 0,
        "period_start": None if item.instant else report.period_start,
        "period_end": report.period_end,
        "filing_id": filing.id,
    }


def build_estonian_statement(
    kind: StatementKind, company: str, filings: Sequence[Any], *, include_empty: bool = False
) -> Statement:
    """Build a statement from Estonian annual reports (one column per fiscal year).

    Amounts are in euros as filed; expenses are negative, as in the reports. ``details`` keeps
    the element behind every value (``ee:Revenue``, ``ee:RevenueConsolidated`` for a group).

    Example:
        >>> filings = EstonianCompany("10238429").annual_accounts(3)  # doctest: +SKIP
        >>> build_estonian_statement("income", "Tallink Grupp", filings)  # doctest: +SKIP
    """
    ordered: list[EstonianFiling] = sorted(filings, key=lambda f: f.fiscal_year)
    items = estonian_items_for(kind)
    records = [rec for item in items for f in ordered if (rec := _value(item, f)) is not None]
    table = pd.DataFrame(index=[i.name for i in items], columns=[f.fiscal_year for f in ordered], dtype=float)
    for rec in records:
        table.loc[rec["item"], rec["fiscal_year"]] = rec["value"]
    if not include_empty:
        table = table.dropna(how="all")
    table.index.name, table.columns.name = "item", "fiscal_year"
    return Statement(kind, company, table, pd.DataFrame(records, columns=_DETAIL_COLUMNS))


class EstonianCompany:
    """An Estonian company, by registry code (annual reports, e-Business Register open data).

    The open data files are large (about 25 MB per fiscal year, zipped): each is downloaded
    once, reduced and cached, then refreshed monthly.

    Example:
        >>> company = EstonianCompany("10238429")  # doctest: +SKIP
        >>> company.financials(consolidated=True).income_statement()  # doctest: +SKIP
    """

    def __init__(self, code: str, *, client: AriregisterClient | None = None) -> None:
        self.code = normalise_code(code)
        self._client = client or AriregisterClient()
        self._record: dict[str, str] | None = None
        self._reports: list[EstonianReport] | None = None
        self._loaded: dict[int, dict[str, tuple[float, str]]] = {}

    @property
    def name(self) -> str:
        """Company name, as registered (the registry code if the register no longer lists it)."""
        if self._record is None:
            self._record = self._client.company(self.code) or {}
        return self._record.get("name") or f"registry code {self.code}"

    @property
    def source_url(self) -> str:
        """The open data the figures come from."""
        return DATASET

    def _elements(self, report: EstonianReport) -> dict[str, tuple[float, str]]:
        if report.id not in self._loaded:
            self._loaded[report.id] = self._client.elements(report)
        return self._loaded[report.id]

    def _all_reports(self) -> list[EstonianReport]:
        if self._reports is None:
            self._reports = self._client.reports(self.code)
        return self._reports

    def accounts(self, *, consolidated: bool = False) -> list[EstonianFiling]:
        """Every annual report (oldest first): the company's own figures, or the group's."""
        return [
            EstonianFiling(r, self, consolidated=consolidated)
            for r in self._all_reports()
            if r.consolidated or not consolidated
        ]

    def annual_accounts(
        self,
        count: int | None = None,
        *,
        start: int | None = None,
        end: int | None = None,
        consolidated: bool = False,
    ) -> list[EstonianFiling]:
        """Annual reports, one per fiscal year, newest first.

        Example:
            >>> [f.fiscal_year for f in EstonianCompany("10238429").annual_accounts(2)]  # doctest: +SKIP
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
            start: First fiscal year (data exist from 2019).
            end: Last fiscal year.
            consolidated: The group's consolidated figures instead of the company's own.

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
        """History of one line item across every annual report (data exist from 2019).

        Example:
            >>> EstonianCompany("10238429").facts("revenue", consolidated=True)["value"]  # doctest: +SKIP
        """
        _check_history_args(metric, start, end)
        filings = self.annual_accounts(start=start, end=end, consolidated=consolidated)
        if not filings:
            raise self._none_found(_describe_span(None, start, end), consolidated)
        expected = _history_years([f.fiscal_year for f in filings], start, end)
        return self._financials(filings, expected, consolidated).history(metric)

    def sales(
        self,
        by: Literal["activity", "country"] = "activity",
        *,
        start: int | None = None,
        end: int | None = None,
    ) -> pd.DataFrame:
        """Sales of every annual report split by activity, or by country of the customers.

        The register does not say whether a split covers the company or its group, and the two
        splits of one report can differ: ``scope`` is worked out by comparing their total with the
        revenue of each. Years without a split have no rows.

        Args:
            by: ``"activity"`` (EMTAK codes, the Estonian version of NACE) or ``"country"``.
            start: First fiscal year (data exist from 2019).
            end: Last fiscal year.

        Returns:
            DataFrame with one row per year and activity or country, largest first: ``fiscal_year``,
            ``code`` (EMTAK code, or the country as the register writes it), ``name`` (broad
            activity, or country in English), ``value`` (euros), ``share`` of the split's total,
            ``scope`` (``"company"``, ``"group"``, or ``"unclear"`` when the total matches neither
            revenue), ``main`` and ``classification`` (activities only) and ``filing_id``.

        Raises:
            ValueError: Unknown ``by``.
            NoFilingsFound: No annual report for the request.

        Example:
            >>> EstonianCompany("10379733").sales("activity", start=2025)  # doctest: +SKIP
        """
        if by not in ("activity", "country"):
            raise ValueError(f'by must be "activity" or "country", not {by!r}.')
        filings = self.annual_accounts(start=start, end=end)
        if not filings:
            raise self._none_found(_describe_span(None, start, end), False)
        records = []
        for filing in sorted(filings, key=lambda f: f.fiscal_year):
            rows = self._client.sales(filing.report, "activities" if by == "activity" else "countries")
            total = math.fsum(r["value"] for r in rows)
            scope = self._sales_scope(filing.report, total)
            for row in sorted(rows, key=lambda r: -r["value"]):
                label = str(row["label"])
                records.append(
                    {
                        "fiscal_year": filing.fiscal_year,
                        "code": label,
                        "name": activity_name(label) if by == "activity" else country_name(label),
                        "value": row["value"],
                        "share": row["value"] / total if total else math.nan,
                        "scope": scope,
                        "main": row.get("main"),
                        "classification": row.get("version"),
                        "filing_id": filing.id,
                    }
                )
        frame = pd.DataFrame(records, columns=_SALES_COLUMNS)
        if by == "country":
            frame = frame.drop(columns=["main", "classification"])
        frame.attrs.update(company=self.name, by=by)
        return frame

    def _sales_scope(self, report: EstonianReport, total: float) -> str:
        """Whose revenue a split adds up to: the company's, its group's, or neither."""
        for scope, consolidated in (("company", False), ("group", True)):
            elements = EstonianFiling(report, self, consolidated=consolidated).elements()
            revenue = elements.get("Revenue") or elements.get("pdf:Müügitulu")
            if revenue is not None and abs(total - revenue[0]) <= max(2.0, abs(revenue[0]) * 0.001):
                return scope
        return "unclear"

    def _financials(
        self, filings: list[EstonianFiling], expected: Sequence[int] | None, consolidated: bool
    ) -> Financials:
        notes = []
        for f in sorted(filings, key=lambda f: f.fiscal_year):
            r = f.report
            elements = f.elements()
            if not elements:
                notes.append(
                    Issue(f.fiscal_year, "figures", "the register publishes no figures for this report")
                )
            elif all(name.startswith("pdf:") for name in elements):
                notes.append(
                    Issue(
                        f.fiscal_year,
                        "PDF report",
                        "filed as a PDF (IFRS): the register gives only revenue, total assets and headcount",
                    )
                )
            if r.legal_form in _NON_PROFIT_FORMS:
                notes.append(
                    Issue(f.fiscal_year, "non-profit", f"annual report of a non-profit ({r.legal_form})")
                )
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
            builder=build_estonian_statement,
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
            f"The Estonian e-Business Register publishes no {what} for {self.name} "
            f"(registry code {self.code}){span}; its open data starts with fiscal year 2019.{hint}"
        )

    def __repr__(self) -> str:
        return f"EstonianCompany(code={self.code!r})"
