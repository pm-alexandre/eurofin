"""Danish companies, listed or not, from the reports filed with the Danish Business Authority.

Looked up by CVR number, always with an explicit country (8 digits are also UK and Dutch
company numbers): ``DanishCompany("38635212")``, ``open_company("DK:38635212")`` or, on the
command line, ``eurofin show DK:38635212``.

The statements are the company's own statutory accounts (Danish Financial Statements Act),
not the group's: like French accounts, a parent company's figures can be far from its
group's.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Sequence
from typing import Any

import pandas as pd
from pydantic import PrivateAttr

from eurofin.company import Financials, _check_history_args, _describe_span, _history_years
from eurofin.concepts import DK_LINE_ITEMS, StatementKind
from eurofin.exceptions import NoFilingsFound
from eurofin.filing import Fact, Filing
from eurofin.sources.virk import DanishReport, VirkClient, load_fact, normalise_cvr
from eurofin.statements import Statement, build_statement

logger = logging.getLogger(__name__)

# "DK:38635212", "FR:552081317": an explicit country before a national company number.
_PREFIX = re.compile(r"^\s*([A-Za-z]{2})\s*:\s*(.+)$")
SUPPORTED_COUNTRIES = ("FR", "DK")


def parse_national_id(query: str, country: str | None = None) -> tuple[str, str] | None:
    """Return ``(country, number)`` when ``query`` is a national company number with a country.

    A prefix (``"DK:38635212"``) or ``country="DK"`` with a number of the right shape. Names,
    LEIs and tickers return ``None``, and so does a bare number without a country: a bare
    SIREN keeps being recognised elsewhere.

    Raises:
        ValueError: The prefix and ``country`` disagree, or the number does not match the
            country's format.

    Example:
        >>> parse_national_id("DK:38 63 52 12"), parse_national_id("38635212", "dk")
        (('DK', '38635212'), ('DK', '38635212'))
        >>> parse_national_id("Vinci", "FR") is None
        True
    """
    match = _PREFIX.match(query)
    if match and match.group(1).upper() in SUPPORTED_COUNTRIES:
        prefix, number = match.group(1).upper(), match.group(2)
        if country is not None and country.upper() != prefix:
            raise ValueError(f"{query!r} says {prefix} but country={country!r}")
        return prefix, _normalise(prefix, number)
    if country is not None and country.upper() == "DK" and re.fullmatch(r"[\d\s.\-]{8,11}", query.strip()):
        return "DK", _normalise("DK", query)
    return None


def _normalise(country: str, number: str) -> str:
    if country == "DK":
        return normalise_cvr(number)
    from eurofin.sources.inpi import normalise_siren

    return normalise_siren(number)


class DanishFiling(Filing):
    """A Danish annual report, read like an ESEF filing (facts loaded on first use)."""

    _report: DanishReport | None = PrivateAttr(default=None)
    _virk: VirkClient | None = PrivateAttr(default=None)
    _name: str | None = PrivateAttr(default=None)

    @classmethod
    def from_report(cls, report: DanishReport, client: VirkClient) -> DanishFiling:
        filing = cls(id=report.key, lei=report.cvr, period_end=report.period_end, json_url=report.xml_url)
        filing._report, filing._virk = report, client
        return filing

    def facts(self) -> list[Fact]:
        if self._facts is None:
            assert self._report is not None and self._virk is not None
            document = self._virk.load_report(self._report)
            self._name = document.get("name")
            self._facts = [load_fact(f) for f in document["facts"]]
        return self._facts

    @property
    def company_name(self) -> str | None:
        """Name of the reporting company, as written in the report."""
        self.facts()
        return self._name

    @property
    def pdf_url(self) -> str | None:
        """The report as filed (PDF), when there is one."""
        return self._report.pdf_url if self._report else None


def build_danish_statement(
    kind: StatementKind, company: str, filings: Sequence[Any], *, include_empty: bool = False
) -> Statement:
    """Build a statement from Danish annual reports (the company's own accounts).

    Cash flow statements are not mapped yet: ``"cash_flow"`` is empty.

    Example:
        >>> reports = DanishCompany("38635212").annual_accounts(3)  # doctest: +SKIP
        >>> build_danish_statement("income", "KONICA", reports)  # doctest: +SKIP
    """
    return build_statement(kind, company, filings, include_empty=include_empty, items=DK_LINE_ITEMS)


class DanishCompany:
    """A Danish company, by CVR number (statutory accounts filed with the Danish Business Authority).

    Example:
        >>> konica = DanishCompany("38635212")  # doctest: +SKIP
        >>> konica.financials(years=2).income_statement()  # doctest: +SKIP
    """

    def __init__(self, cvr: str, *, client: VirkClient | None = None) -> None:
        self.cvr = normalise_cvr(cvr)
        self._client = client or VirkClient()
        self._filings: list[DanishFiling] | None = None

    @property
    def name(self) -> str:
        """Company name, as written in its latest annual report."""
        filings = self.accounts()
        return (filings[-1].company_name if filings else None) or f"CVR {self.cvr}"

    @property
    def source_url(self) -> str:
        """Public page of the company on the Danish central business register."""
        return f"https://datacvr.virk.dk/enhed/virksomhed/{self.cvr}"

    def accounts(self) -> list[DanishFiling]:
        """Every annual report with XBRL data, oldest first."""
        if self._filings is None:
            reports = self._client.list_reports(self.cvr)
            self._filings = [DanishFiling.from_report(r, self._client) for r in reports]
        return list(self._filings)

    def annual_accounts(
        self, count: int | None = None, *, start: int | None = None, end: int | None = None
    ) -> list[DanishFiling]:
        """Annual reports, one per fiscal year, newest first.

        Example:
            >>> [f.fiscal_year for f in DanishCompany("38635212").annual_accounts(3)]  # doctest: +SKIP
            [2026, 2025, 2024]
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
            NoFilingsFound: No annual report with XBRL data for the request.
        """
        if years is None and start is None:
            years = 3
        filings = self.annual_accounts(years, start=start, end=end)
        if not filings:
            raise self._no_reports(_describe_span(years, start, end))
        expected = None
        if start is not None:
            expected = range(start, (end if end is not None else max(f.fiscal_year for f in filings)) + 1)
        return Financials(self.name, filings, expected, builder=build_danish_statement, accounts="statutory")

    def facts(self, metric: str, *, start: int | None = None, end: int | None = None) -> pd.DataFrame:
        """Long history of one line item across every annual report with XBRL data (since ~2013).

        Example:
            >>> DanishCompany("38635212").facts("revenue")["value"]  # doctest: +SKIP
        """
        _check_history_args(metric, start, end)
        filings = self.annual_accounts(start=start, end=end)
        if not filings:
            raise self._no_reports(_describe_span(None, start, end))
        expected = _history_years([f.fiscal_year for f in filings], start, end)
        fin = Financials(self.name, filings, expected, builder=build_danish_statement, accounts="statutory")
        return fin.history(metric)

    def _no_reports(self, span: str) -> NoFilingsFound:
        return NoFilingsFound(
            f"The Danish Business Authority has no annual report with XBRL data for CVR {self.cvr}{span}. "
            "Reports are machine-readable from about 2013; earlier ones are scanned images."
        )

    def __repr__(self) -> str:
        return f"DanishCompany(cvr={self.cvr!r})"
