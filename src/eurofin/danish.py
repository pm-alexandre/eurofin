"""Danish companies, listed or not, from the reports filed with the Danish Business Authority.

Looked up by CVR number, always with an explicit country (8 digits are also UK and Dutch
company numbers): ``DanishCompany("38635212")``, ``open_company("DK:38635212")`` or, on the
command line, ``eurofin show DK:38635212``.

Three kinds of accounts, picked automatically from the latest report (or with ``accounts=``):

- **consolidated IFRS**: groups reporting under IFRS, listed or not (LEGO, Danfoss...), file an
  IFRS instance (ESEF format) next to their report;
- **consolidated Danish GAAP**: groups under the Danish Financial Statements Act tag their
  group figures with ``cmn:ConsolidatedSoloDimension`` in their report;
- **statutory**: every other company, the accounts of the legal entity itself.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Sequence
from typing import Any, Literal

import pandas as pd
from pydantic import PrivateAttr

from eurofin.checks import Issue
from eurofin.company import Financials, _check_history_args, _describe_span, _history_years
from eurofin.concepts import DK_LINE_ITEMS, StatementKind
from eurofin.exceptions import NoFilingsFound
from eurofin.filing import Fact, Filing
from eurofin.sources.virk import CONSOLIDATED, DanishReport, VirkClient, load_fact, normalise_cvr
from eurofin.statements import Statement, build_statement

logger = logging.getLogger(__name__)

# "DK:38635212", "FR:552081317": an explicit country before a national company number.
_PREFIX = re.compile(r"^\s*([A-Za-z]{2})\s*:\s*(.+)$")
SUPPORTED_COUNTRIES = ("FR", "DK", "FI", "SK", "LV", "EE", "GB", "RO", "NO", "BE", "LU")

Basis = Literal["ifrs", "group", "solo"]
DanishAccounts = Literal["auto", "consolidated", "statutory"]
BASIS_LABELS: dict[Basis, str] = {
    "ifrs": "consolidated IFRS accounts (ESEF report)",
    "group": "consolidated Danish GAAP accounts",
    "solo": "statutory Danish GAAP accounts of the company itself",
}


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
        >>> parse_national_id("FI:0681365-1"), parse_national_id("SK:00 681 300")
        (('FI', '0681365-1'), ('SK', '00681300'))
        >>> parse_national_id("LV:40003032949"), parse_national_id("EE:10238429")
        (('LV', '40003032949'), ('EE', '10238429'))
        >>> parse_national_id("GB:445790"), parse_national_id("SC123456", "gb")
        (('GB', '00445790'), ('GB', 'SC123456'))
        >>> parse_national_id("UK:445790"), parse_national_id("445790", "uk")
        (('GB', '00445790'), ('GB', '00445790'))
        >>> parse_national_id("RO:RO160796"), parse_national_id("160796", "ro")
        (('RO', '160796'), ('RO', '160796'))
        >>> parse_national_id("NO:923 609 016"), parse_national_id("923609016", "no")
        (('NO', '923609016'), ('NO', '923609016'))
        >>> parse_national_id("BE:0403.170.701"), parse_national_id("BE0403170701", "be")
        (('BE', '0403170701'), ('BE', '0403170701'))
        >>> parse_national_id("LU:B 10.807"), parse_national_id("B10807", "lu")
        (('LU', 'B10807'), ('LU', 'B10807'))
        >>> parse_national_id("Vinci", "FR") is None
        True
    """
    match = _PREFIX.match(query)
    prefix = {"UK": "GB"}.get(match.group(1).upper(), match.group(1).upper()) if match else ""
    if country is not None:
        country = {"UK": "GB"}.get(country.strip().upper(), country.strip().upper())
    if match and prefix in SUPPORTED_COUNTRIES:
        number = match.group(2)
        if country is not None and country.upper() != prefix:
            raise ValueError(f"{query!r} says {prefix} but country={country!r}")
        return prefix, _normalise(prefix, number)
    if (
        country is not None
        and country.upper() in ("DK", "FI", "SK", "LV", "EE", "GB", "RO", "NO", "BE", "LU")
        and (
            re.fullmatch(r"[\d\s.\-]{6,11}", query.strip())
            or (country.upper() == "GB" and re.fullmatch(r"[A-Za-z]{2}\d{6}", query.strip()))
            or (country.upper() == "LU" and re.fullmatch(r"[A-Za-z]\s?[\d\s.]{1,9}", query.strip()))
        )
    ):
        return country.upper(), _normalise(country.upper(), query)
    return None


def _normalise(country: str, number: str) -> str:
    if country == "DK":
        return normalise_cvr(number)
    if country == "FI":
        from eurofin.sources.prh import normalise_business_id

        return normalise_business_id(number)
    if country == "SK":
        from eurofin.sources.ruz import normalise_ico

        return normalise_ico(number)
    if country == "LV":
        from eurofin.sources.ur import normalise_regcode

        return normalise_regcode(number)
    if country == "EE":
        from eurofin.sources.ariregister import normalise_code

        return normalise_code(number)
    if country == "GB":
        from eurofin.sources.companies_house import normalise_company_number

        return normalise_company_number(number)
    if country == "RO":
        from eurofin.sources.anaf import normalise_cui

        return normalise_cui(number)
    if country == "NO":
        from eurofin.sources.brreg import normalise_orgnr

        return normalise_orgnr(number)
    if country == "BE":
        from eurofin.sources.nbb import normalise_enterprise_number

        return normalise_enterprise_number(number)
    if country == "LU":
        from eurofin.sources.statec import normalise_rcs

        return normalise_rcs(number)
    from eurofin.sources.inpi import normalise_siren

    return normalise_siren(number)


class DanishFiling(Filing):
    """A Danish annual report, read like an ESEF filing (facts loaded on first use).

    ``basis`` says which figures are the main statements: the IFRS instance (``"ifrs"``), the
    group figures of the Danish GAAP report (``"group"``) or the company's own (``"solo"``).
    """

    _report: DanishReport | None = PrivateAttr(default=None)
    _virk: VirkClient | None = PrivateAttr(default=None)
    _name: str | None = PrivateAttr(default=None)
    _basis: Basis = PrivateAttr(default="solo")

    @classmethod
    def from_report(cls, report: DanishReport, client: VirkClient, basis: Basis = "solo") -> DanishFiling:
        filing = cls(id=report.key, lei=report.cvr, period_end=report.period_end, json_url=report.xml_url)
        filing._report, filing._virk, filing._basis = report, client, basis
        return filing

    def with_basis(self, basis: Basis) -> DanishFiling:
        """The same report, read on another basis."""
        assert self._report is not None and self._virk is not None
        return DanishFiling.from_report(self._report, self._virk, basis)

    @property
    def basis(self) -> Basis:
        return self._basis

    @property
    def has_ifrs(self) -> bool:
        """True if the report comes with an IFRS (ESEF) instance."""
        return self._report is not None and self._report.esef_url is not None

    def has_group_figures(self) -> bool:
        """True if the Danish GAAP report tags consolidated (group) figures."""
        return any(f.dimensions == CONSOLIDATED for f in self._load(esef=False)[1])

    def _load(self, *, esef: bool) -> tuple[str | None, list[Fact]]:
        assert self._report is not None and self._virk is not None
        document = self._virk.load_report(self._report, esef=esef)
        return document.get("name"), [load_fact(f) for f in document["facts"]]

    def facts(self) -> list[Fact]:
        if self._facts is None:
            name, self._facts = self._load(esef=self._basis == "ifrs")
            self._name = self._name or name
        return self._facts

    def _is_main(self, fact: Fact) -> bool:
        if self._basis == "group":
            return fact.dimensions == CONSOLIDATED
        return not fact.dimensions

    @property
    def company_name(self) -> str | None:
        """Name of the reporting company, as written in the report."""
        if self._name is None:
            self._name = self._load(esef=False)[0]
        return self._name

    @property
    def pdf_url(self) -> str | None:
        """The report as filed (PDF), when there is one."""
        return self._report.pdf_url if self._report else None

    @property
    def report_url(self) -> str | None:
        """The report as published: the PDF, or the HTML (iXBRL) version for recent years."""
        return (self._report.pdf_url or self._report.html_url) if self._report else None


def build_danish_statement(
    kind: StatementKind, company: str, filings: Sequence[Any], *, include_empty: bool = False
) -> Statement:
    """Build a statement from Danish GAAP reports (group or company figures, per filing basis).

    Small and medium-sized companies may omit the cash flow statement: ``"cash_flow"`` is then empty.

    Example:
        >>> reports = DanishCompany("38635212").annual_accounts(3)  # doctest: +SKIP
        >>> build_danish_statement("income", "KONICA", reports)  # doctest: +SKIP
    """
    return build_statement(kind, company, filings, include_empty=include_empty, items=DK_LINE_ITEMS)


class DanishCompany:
    """A Danish company, by CVR number (annual reports filed with the Danish Business Authority).

    Example:
        >>> konica = DanishCompany("38635212")  # doctest: +SKIP
        >>> konica.financials(years=2).income_statement()  # doctest: +SKIP
        >>> lego = DanishCompany("54562519")  # consolidated IFRS  # doctest: +SKIP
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
        self,
        years: int | None = None,
        *,
        start: int | None = None,
        end: int | None = None,
        accounts: DanishAccounts = "auto",
    ) -> Financials:
        """Statements of the most recent fiscal years (3 by default), or of a range.

        Args:
            years: Number of most recent fiscal years.
            start: First fiscal year.
            end: Last fiscal year.
            accounts: ``"consolidated"`` (the group: IFRS if the latest report has an IFRS
                instance, else the group figures of the Danish GAAP report), ``"statutory"``
                (the company itself, Danish GAAP) or ``"auto"`` (consolidated when the latest
                report has group figures, statutory otherwise). One basis is used for every
                year, so years are comparable; a year whose report lacks it is ``NaN``.

        Raises:
            NoFilingsFound: No annual report with XBRL data for the request, or no
                consolidated accounts when ``accounts="consolidated"``.
        """
        if years is None and start is None:
            years = 3
        filings = self.annual_accounts(years, start=start, end=end)
        if not filings:
            raise self._no_reports(_describe_span(years, start, end))
        expected = None
        if start is not None:
            expected = range(start, (end if end is not None else max(f.fiscal_year for f in filings)) + 1)
        return self._financials(filings, expected, accounts)

    def facts(
        self,
        metric: str,
        *,
        start: int | None = None,
        end: int | None = None,
        accounts: DanishAccounts = "auto",
    ) -> pd.DataFrame:
        """Long history of one line item across every annual report with XBRL data (since ~2013).

        Example:
            >>> DanishCompany("38635212").facts("revenue")["value"]  # doctest: +SKIP
        """
        _check_history_args(metric, start, end)
        filings = self.annual_accounts(start=start, end=end)
        if not filings:
            raise self._no_reports(_describe_span(None, start, end))
        expected = _history_years([f.fiscal_year for f in filings], start, end)
        return self._financials(filings, expected, accounts).history(metric)

    def _financials(
        self, filings: list[DanishFiling], expected: Sequence[int] | None, accounts: DanishAccounts
    ) -> Financials:
        basis = self._basis(filings[0], accounts)
        chosen = [f.with_basis(basis) for f in filings]
        notes = []
        if basis == "ifrs":
            notes = [
                Issue(f.fiscal_year, "no IFRS report", "no IFRS (ESEF) instance filed for this year")
                for f in filings
                if not f.has_ifrs
            ]
        elif basis == "group":
            notes = [
                Issue(f.fiscal_year, "no group figures", "the report tags no consolidated (group) figures")
                for f in filings
                if not f.has_group_figures()
            ]
        builder = build_statement if basis == "ifrs" else build_danish_statement
        return Financials(
            self.name,
            chosen,
            expected,
            builder=builder,
            notes=notes,
            accounts="statutory" if basis == "solo" else "consolidated",
            basis=BASIS_LABELS[basis],
        )

    def _basis(self, latest: DanishFiling, accounts: DanishAccounts) -> Basis:
        if accounts == "statutory":
            return "solo"
        if latest.has_ifrs:
            return "ifrs"
        if latest.has_group_figures():
            return "group"
        if accounts == "consolidated":
            raise NoFilingsFound(
                f"The {latest.fiscal_year} report of CVR {self.cvr} has no consolidated accounts "
                "(no IFRS instance, no group figures tagged). Use accounts='statutory'."
            )
        return "solo"

    def _no_reports(self, span: str) -> NoFilingsFound:
        return NoFilingsFound(
            f"The Danish Business Authority has no annual report with XBRL data for CVR {self.cvr}{span}. "
            "Reports are machine-readable from about 2013; earlier ones are scanned images."
        )

    def __repr__(self) -> str:
        return f"DanishCompany(cvr={self.cvr!r})"
