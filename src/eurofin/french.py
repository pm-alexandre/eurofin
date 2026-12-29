"""French companies: statutory annual accounts filed with the commercial courts (INPI).

Unlike :class:`eurofin.Company` (consolidated IFRS accounts of listed groups), these are the
accounts of one legal entity under French GAAP, as keyed in by INPI from the cerfa forms.
"""

from __future__ import annotations

import calendar
import logging
import math
from collections.abc import Callable, Sequence
from datetime import date, timedelta
from typing import Any, Literal

import pandas as pd

from eurofin._lookup import find_unlisted, is_name, national_id, registry_matches, split_named
from eurofin.belgian import BelgianCompany
from eurofin.checks import Issue
from eurofin.company import (
    _LEI_RE,
    AnyCompany,
    Company,
    Financials,
    _check_history_args,
    _describe_span,
    _history_years,
)
from eurofin.concepts import (
    FR_CONSOLIDATED_ITEMS,
    CerfaLine,
    FrenchLineItem,
    StatementKind,
    cerfa_formula,
    french_items_for,
)
from eurofin.countries import normalise_country
from eurofin.danish import DanishCompany, parse_national_id
from eurofin.estonian import EstonianCompany
from eurofin.exceptions import AmbiguousCompany, CompanyNotFound, NoFilingsFound, SourceUnavailable
from eurofin.find import FIND_SOURCES
from eurofin.finnish import FinnishCompany
from eurofin.latvian import LatvianCompany
from eurofin.luxembourg import LuxembourgCompany
from eurofin.norwegian import NorwegianCompany
from eurofin.romanian import RomanianCompany
from eurofin.slovak import SlovakCompany
from eurofin.sources.inpi import (
    CONFIDENTIALITY,
    NOT_KEYED_REASONS,
    InpiAccounts,
    InpiClient,
    is_siren,
    normalise_siren,
)
from eurofin.sources.recherche_entreprises import FrenchCompanySearch, match_tier
from eurofin.sources.xbrl_filings import XbrlFilingsClient
from eurofin.statements import _DETAIL_COLUMNS, Statement
from eurofin.uk import UKCompany

logger = logging.getLogger(__name__)

SUPPORTED_KINDS = {"C": "complete", "S": "simplified"}
CONSOLIDATED_KIND = "K"
CONSOLIDATED_BASIS = (
    "consolidated group accounts filed with the commercial court (IFRS for listed groups, French "
    "GAAP otherwise), as keyed in by INPI on the French consolidated form"
)
_CONFIDENTIAL_INCOME = {"2", "4"}  # income statement not published


class FrenchCompany:
    """A French company, looked up by SIREN or name, with its statutory accounts from INPI.

    Needs a free INPI account with API access (``INPI_USERNAME`` / ``INPI_PASSWORD``
    environment variables); name search uses the public "API Recherche d'entreprises".

    Args:
        query: SIREN (9 digits), SIRET (14 digits) or company name.
        client: Optional INPI client (credentials, cache, HTTP).
        search: Optional name-search client.

    Raises:
        CompanyNotFound: No company matches the name.
        AmbiguousCompany: Several companies match; the error lists them with their SIREN.

    Example:
        >>> michelin = FrenchCompany("855200887")  # doctest: +SKIP
        >>> michelin.financials(start=2021).income_statement()  # doctest: +SKIP
    """

    def __init__(
        self,
        query: str,
        *,
        client: InpiClient | None = None,
        search: FrenchCompanySearch | None = None,
    ) -> None:
        self._client = client or InpiClient()
        self._search = search
        if is_siren(query):
            self.siren = normalise_siren(query)
            self._name: str | None = None
        else:
            self.siren, self._name = self._resolve(query)
        self._accounts: list[InpiAccounts] | None = None

    def _resolve(self, query: str) -> tuple[str, str]:
        self._search = self._search or FrenchCompanySearch()
        matches = self._search.search(query, limit=10)
        if not matches:
            raise CompanyNotFound(query, source="the French company register", identifier="SIREN")
        tiers = [match_tier(query, m) for m in matches]
        exact_large = [m for m, t in zip(matches, tiers, strict=True) if t == 0]
        exact_small = [m for m, t in zip(matches, tiers, strict=True) if t == 2]
        # A large company named exactly so wins; a small one only if no large company matches.
        chosen = exact_large if exact_large or 1 in tiers else exact_small
        if len(chosen) == 1:
            return chosen[0]["siren"], chosen[0]["name"]
        if len(matches) == 1:
            return matches[0]["siren"], matches[0]["name"]
        listing = [(m["siren"], _describe(m)) for m in matches]  # largest and closest first
        raise AmbiguousCompany(query, listing, identifier="SIREN")

    @property
    def name(self) -> str:
        """Company name (from its latest accounts when looked up by SIREN)."""
        if self._name is None:
            accounts = self.accounts()
            self._name = accounts[0].name if accounts else self.siren
        return self._name

    @property
    def source_url(self) -> str:
        """Public page of the company on data.inpi.fr."""
        return f"https://data.inpi.fr/entreprises/{self.siren}"

    def accounts(self) -> list[InpiAccounts]:
        """Every set of accounts keyed in by INPI, newest closing first (all types).

        Example:
            >>> [(a.period_end, a.kind) for a in FrenchCompany("855200887").accounts()]  # doctest: +SKIP
        """
        if self._accounts is None:
            self._accounts = self._client.list_accounts(self.siren)
        return list(self._accounts)

    def annual_accounts(
        self,
        count: int | None = None,
        *,
        start: int | None = None,
        end: int | None = None,
        consolidated: bool = False,
    ) -> list[InpiAccounts]:
        """Annual accounts of one type, one per fiscal year, newest first.

        Statutory accounts (complete or simplified) by default; with ``consolidated=True``, the
        group's consolidated accounts. Bank and insurance accounts are not supported and are left
        out. When a year was filed several times, keyed-in figures win, then the latest filing.

        Example:
            >>> michelin = FrenchCompany("855200887")
            >>> [a.fiscal_year for a in michelin.annual_accounts(start=2022)]  # doctest: +SKIP
        """
        kinds = {CONSOLIDATED_KIND} if consolidated else set(SUPPORTED_KINDS)
        by_year: dict[int, InpiAccounts] = {}
        for acc in self.accounts():
            if acc.kind not in kinds:
                logger.info(
                    "%s: skipping %s accounts of %s (other type)",
                    self.siren,
                    acc.kind,
                    acc.period_end,
                )
                continue
            if (end is not None and acc.fiscal_year > end) or (start is not None and acc.fiscal_year < start):
                continue
            current = by_year.get(acc.fiscal_year)
            if current is None or _preference(acc) > _preference(current):
                by_year[acc.fiscal_year] = acc
        selected = [by_year[y] for y in sorted(by_year, reverse=True)]
        return selected[:count] if count is not None else selected

    def financials(
        self,
        years: int | None = None,
        *,
        start: int | None = None,
        end: int | None = None,
        consolidated: bool = False,
    ) -> Financials:
        """Return the statements of several fiscal years.

        Args:
            years: Number of most recent fiscal years (default 3 when no ``start``).
            start: First fiscal year (inclusive).
            end: Last fiscal year (inclusive).
            consolidated: The group's consolidated accounts instead of the company's own
                statutory accounts. Fewer line items: only those INPI keys in consistently.

        Raises:
            NoFilingsFound: INPI has no accounts of that type for the request.

        Example:
            >>> FrenchCompany("855200887").financials(years=2).balance_sheet()  # doctest: +SKIP
            >>> FrenchCompany("855200887").financials(consolidated=True).income_statement()  # doctest: +SKIP
        """
        if years is not None and years < 1:
            raise ValueError("years must be at least 1")
        if start is not None and end is not None and start > end:
            raise ValueError(f"start ({start}) is after end ({end})")
        if years is None and start is None:
            years = 3
        accounts = self.annual_accounts(years, start=start, end=end, consolidated=consolidated)
        if not accounts:
            raise NoFilingsFound(self._none_found(_describe_span(years, start, end), consolidated))
        expected = None
        if start is not None:
            expected = range(start, (end if end is not None else max(a.fiscal_year for a in accounts)) + 1)
        return self._financials(accounts, expected, consolidated)

    def _financials(
        self, accounts: list[InpiAccounts], expected: Sequence[int] | None, consolidated: bool
    ) -> Financials:
        return Financials(
            self.name,
            accounts,
            expected,
            builder=build_french_statement,
            notes=accounts_notes(accounts)
            + (prior_year_notes(accounts, self.annual_accounts(consolidated=True)) if consolidated else []),
            accounts="consolidated" if consolidated else "statutory",
            basis=CONSOLIDATED_BASIS if consolidated else None,
        )

    def _none_found(self, span: str, consolidated: bool) -> str:
        if consolidated:
            return (
                f"INPI has no consolidated accounts for {self.name} (SIREN {self.siren}){span}. Only "
                "the parent company of a group files them; INPI has accounts filed since 1 January 2017."
            )
        return (
            f"INPI has no complete or simplified annual accounts for {self.name} (SIREN {self.siren})"
            f"{span}. INPI has accounts filed since 1 January 2017; some companies file late or only "
            "consolidated accounts (consolidated=True)."
        )

    def facts(
        self, metric: str, *, start: int | None = None, end: int | None = None, consolidated: bool = False
    ) -> pd.DataFrame:
        """Return the long history of one line item, across every set of accounts INPI holds.

        INPI has accounts filed since 2017. Each year's value comes from that year's accounts;
        years without accounts, with confidential or not keyed-in figures, are ``NaN``.

        Args:
            metric: French line item name, e.g. ``"revenue"`` (see ``eurofin items --source inpi``).
            start: First fiscal year (inclusive); defaults to the oldest accounts.
            end: Last fiscal year (inclusive); defaults to the latest accounts.
            consolidated: The group's consolidated accounts instead of the statutory ones.

        Returns:
            DataFrame indexed by ``fiscal_year`` (see :meth:`eurofin.Company.facts`); ``concept``
            is the cerfa formula used.

        Raises:
            ValueError: Unknown metric, a ratio, or ``start`` after ``end``.
            NoFilingsFound: INPI has no complete or simplified accounts in the requested years.

        Example:
            >>> FrenchCompany("855200887").facts("revenue")["value"]  # doctest: +SKIP
        """
        _check_history_args(metric, start, end)
        accounts = self.annual_accounts(start=start, end=end, consolidated=consolidated)
        if not accounts:
            raise NoFilingsFound(self._none_found(_describe_span(None, start, end), consolidated))
        expected = _history_years([a.fiscal_year for a in accounts], start, end)
        return self._financials(accounts, expected, consolidated).history(metric)

    def __repr__(self) -> str:
        return f"FrenchCompany(name={self._name or '?'!r}, siren={self.siren!r})"


def _describe(match: dict[str, Any]) -> str:
    revenue = match.get("revenue")
    turnover = f"revenue {revenue / 1e6:,.0f} M€" if revenue else ""
    parts = [
        match["name"],
        match.get("postcode", ""),
        match.get("city", ""),
        match.get("category", ""),
        turnover,
    ]
    return " · ".join(p for p in parts if p)


def _preference(acc: InpiAccounts) -> tuple[bool, date]:
    return (acc.keyed_in and acc.confidentiality != "1", acc.filed_on or date.min)


def accounts_notes(accounts: Sequence[InpiAccounts]) -> list[Issue]:
    """Explain why figures of some accounts are missing or should be read with care.

    Example:
        >>> [str(i) for i in accounts_notes(FrenchCompany("...").annual_accounts())]  # doctest: +SKIP
        ['2023: income statement not published (confidential)']
    """
    notes = []
    for acc in sorted(accounts, key=lambda a: a.fiscal_year):
        year = acc.fiscal_year
        if not acc.keyed_in:
            reason = NOT_KEYED_REASONS.get(acc.entry_code, f"code {acc.entry_code}")
            notes.append(Issue(year, "not keyed in", f"INPI did not key in the figures: {reason}"))
        elif acc.confidentiality == "1":
            notes.append(Issue(year, "confidential", CONFIDENTIALITY["1"]))
        elif acc.confidentiality in _CONFIDENTIAL_INCOME:
            notes.append(Issue(year, "confidential", "income statement not published (confidential)"))
        if acc.keyed_in and acc.entry_code in {"1", "1A"}:
            what = "inconsistencies" if acc.entry_code == "1" else "missing data"
            notes.append(
                Issue(year, "source", f"INPI noted {what} in the filed document (figures keyed in as filed)")
            )
        if acc.months is not None and acc.months != 12:
            notes.append(Issue(year, "duration", f"the fiscal year lasts {acc.months} months, not 12"))
    return notes


_PRIOR_COLUMN = {"m1": "m2", "m3": "m4"}  # column of the prior-year comparative, page by page
_CROSS_CHECKED = ("revenue", "net_income", "net_income_attributable_to_parent", "total_assets")


def prior_year_notes(accounts: Sequence[InpiAccounts], pool: Sequence[InpiAccounts]) -> list[Issue]:
    """Flag consolidated figures that differ from the comparative of the next year's accounts.

    Consolidated accounts give each line for the year and the year before. When a year's figure
    differs from the one the next accounts give for it, the group restated it, or INPI keyed in
    one of the two documents differently (for instance the parent company's own balance sheet).

    Args:
        accounts: The accounts shown.
        pool: Every consolidated accounts of the company, to find each year's next accounts.

    Example:
        >>> [str(i) for i in prior_year_notes(accounts, accounts)][:1]  # doctest: +SKIP
        ['2023: total assets: 13,958,000,000 in the 2023 accounts, 35,195,000,000 ...']
    """
    by_year = {a.fiscal_year: a for a in pool if a.kind == CONSOLIDATED_KIND and a.keyed_in}
    notes = []
    for acc in sorted(accounts, key=lambda a: a.fiscal_year):
        if acc.kind != CONSOLIDATED_KIND or not acc.keyed_in:
            continue
        nxt, prev = by_year.get(acc.fiscal_year + 1), by_year.get(acc.fiscal_year - 1)
        for item in FR_CONSOLIDATED_ITEMS:
            if item.name not in _CROSS_CHECKED:
                continue
            lines = item.layouts[CONSOLIDATED_KIND]
            name = item.label.split(" (")[0].lower()
            own = _sum_lines(acc, lines)
            later = _sum_lines(nxt, lines, prior=True) if nxt else None
            # A prior-year column keyed in as 0 means left blank (seen at Air Liquide): no comparison.
            if own is not None and later and abs(own - later) > 0.005 * max(abs(own), abs(later)):
                notes.append(
                    Issue(
                        acc.fiscal_year,
                        "prior year",
                        f"{name}: {own:,.0f} in the {acc.fiscal_year} accounts, {later:,.0f} as prior-year "
                        f"figure in the {acc.fiscal_year + 1} accounts (restated, or keyed in differently "
                        "by INPI)",
                    )
                )
            # An unchanged figure to the euro is no coincidence: the document of the year before
            # was keyed in again (seen at Air Liquide and Danone).
            before = _sum_lines(prev, lines) if prev else None
            if own and own == before:
                notes.append(
                    Issue(
                        acc.fiscal_year,
                        "repeated",
                        f"{name}: {own:,.0f}, exactly as in the {acc.fiscal_year - 1} accounts (probably "
                        "the previous year's figures keyed in again)",
                    )
                )
    return notes


def _sum_lines(acc: InpiAccounts, lines: Sequence[CerfaLine], *, prior: bool = False) -> float | None:
    """Sum of the lines filled in (year N, or the prior-year column), ``None`` if none is."""
    values = [
        acc.amount(line.page, line.code, _PRIOR_COLUMN[line.column] if prior else line.column)
        for line in lines
    ]
    if all(v is None for v in values):
        return None
    return math.fsum(v or 0.0 for v in values)


def _period_start(acc: InpiAccounts) -> date | None:
    """First day of the fiscal year, from its closing date and length in months."""
    if acc.months is None:
        return None
    end = acc.period_end
    year, month0 = divmod(end.year * 12 + end.month - 1 - acc.months, 12)
    month = month0 + 1
    if end.day == calendar.monthrange(end.year, end.month)[1]:  # closing at month end (usual case)
        return date(year, month, calendar.monthrange(year, month)[1]) + timedelta(days=1)
    return date(year, month, min(end.day, calendar.monthrange(year, month)[1])) + timedelta(days=1)


def _value(item: FrenchLineItem, acc: InpiAccounts, kind: StatementKind) -> dict[str, Any] | None:
    lines = item.layouts.get(acc.kind)
    if not lines or not acc.keyed_in or acc.confidentiality == "1":
        return None
    if kind == "income" and acc.confidentiality in _CONFIDENTIAL_INCOME:
        return None
    # A blank box on a cerfa form means nil: sum the lines filled in (e.g. a company reporting
    # wages and social charges on one line), and give NaN only when none of them is.
    reported = [
        (line, a) for line in lines if (a := acc.amount(line.page, line.code, line.column)) is not None
    ]
    if not reported:
        return None
    raw = math.fsum(a * line.factor for line, a in reported)
    return {
        "item": item.name,
        "fiscal_year": acc.fiscal_year,
        "value": raw * item.sign + 0.0,  # + 0.0: no "-0" for a nil expense
        "concept": cerfa_formula([line for line, _ in reported]),
        "xbrl_value": raw,
        "sign": item.sign,
        "unit": f"iso4217:{acc.currency}",
        "decimals": 0,
        "period_start": None if item.instant else _period_start(acc),
        "period_end": acc.period_end,
        "filing_id": acc.id,
    }


def build_french_statement(
    kind: StatementKind, company: str, filings: Sequence[Any], *, include_empty: bool = False
) -> Statement:
    """Build a statement from INPI accounts (one column per fiscal year).

    French statutory accounts have no cash flow statement: ``"cash_flow"`` is empty.

    Example:
        >>> accounts = FrenchCompany("855200887").annual_accounts(3)  # doctest: +SKIP
        >>> build_french_statement("income", "MICHELIN", accounts)  # doctest: +SKIP
    """
    accounts: list[InpiAccounts] = sorted(filings, key=lambda a: a.fiscal_year)
    items = french_items_for(kind, consolidated=any(a.kind == CONSOLIDATED_KIND for a in accounts))
    years = [a.fiscal_year for a in accounts]
    records = [rec for item in items for acc in accounts if (rec := _value(item, acc, kind)) is not None]
    table = pd.DataFrame(index=[i.name for i in items], columns=years, dtype=float)
    for rec in records:
        table.loc[rec["item"], rec["fiscal_year"]] = rec["value"]
    if not include_empty:
        table = table.dropna(how="all")
    table.index.name = "item"
    table.columns.name = "fiscal_year"
    return Statement(kind, company, table, pd.DataFrame(records, columns=_DETAIL_COLUMNS))


Source = Literal["auto", "esef", "inpi", "dk", "fi", "sk", "lv", "ee", "gb", "ro", "no", "be", "lu"]


def open_company(
    query: str,
    *,
    source: Source = "auto",
    country: str | None = None,
    esef_client: XbrlFilingsClient | None = None,
    listed_only: bool = False,
) -> (
    Company
    | FrenchCompany
    | DanishCompany
    | FinnishCompany
    | SlovakCompany
    | LatvianCompany
    | EstonianCompany
    | UKCompany
    | RomanianCompany
    | NorwegianCompany
    | BelgianCompany
    | LuxembourgCompany
):
    """Open any company, listed or not, by name or by number.

    A name is looked up among listed companies first, then in the national registries. With a
    country before it (``"LV:lidl"``), only that country's registry is searched. A name that
    several companies bear is never guessed: the error lists them with the id to pass.

    Args:
        query: Name, ticker, LEI, SIREN, or a country prefix and a number or name
            (``"DK:38635212"``, ``"LV:lidl"``).
        source: ``"auto"``, ``"esef"`` for listed companies only (consolidated IFRS accounts), or
            one registry (``"inpi"`` for France, ``"dk"``, ``"lv"``...).
        country: ISO country code: narrows a name search, or says whose registry a number is from.
        esef_client: Optional client for listed companies.
        listed_only: Search a bare name among listed companies only.

    Raises:
        CompanyNotFound: No company matches.
        AmbiguousCompany: Several companies match.
        SourceUnavailable: filings.xbrl.org does not answer; the message lists the unlisted
            companies found with this name.

    Example:
        >>> open_company("855200887")  # a SIREN: INPI  # doctest: +SKIP
        FrenchCompany(name=?, siren='855200887')
        >>> open_company("Vinci")  # doctest: +SKIP
        Company(name='VINCI', lei='213800WFQ334R8UXUG83')
        >>> open_company("LV:lidl latvija").name  # doctest: +SKIP
    """
    if country is not None:
        country = normalise_country(country)
    registries = _registries()
    if source != "auto":
        if source == "esef":
            return Company(query, country=country, client=esef_client)
        code = "FR" if source == "inpi" else source.upper()
        if code != "FR" and is_name(code, query.split(":", 1)[-1].strip()):
            query = national_id(code, query.split(":", 1)[-1].strip())
        return registries[code](query.split(":", 1)[-1])

    named = split_named(query)
    if named is not None:
        code, name = named
        if country is not None and country != code:
            raise ValueError(f"{query!r} says {code} but country={country!r}")
        if code not in registries:  # no registry here: the country's listed companies
            return Company(name, country=code, client=esef_client)
        if code == "FR":
            return FrenchCompany(name)
        query = national_id(code, name)
    national = parse_national_id(query, country)
    if national is not None:
        code, number = national
        return registries[code](number)
    if is_siren(query):
        return FrenchCompany(query)
    try:
        return Company(query, country=country, client=esef_client)
    except CompanyNotFound as exc:
        if listed_only or exc.hint or _LEI_RE.match(query.strip().upper()):
            raise
        if country is None:
            found = find_unlisted(query)
        elif country == "FR":
            return FrenchCompany(query)
        else:
            found = national_id(country, query) if country in FIND_SOURCES else None
        if found is None:
            raise
    except SourceUnavailable as exc:
        if listed_only or _LEI_RE.match(query.strip().upper()):
            raise
        # Never open an unlisted company by itself here: a listed one may have the same name.
        rows, _ = registry_matches(query, country)
        if not rows:
            raise
        listing = "\n".join(f"  - {r['company']} (id {r['id']})" for r in rows[:15])
        raise SourceUnavailable(
            f"{exc}\nIn the national registries, these companies match {query!r}; pass the id to "
            f"open one:\n{listing}"
        ) from exc
    national = parse_national_id(found, None)
    return registries[national[0]](national[1]) if national else FrenchCompany(found)


def _registries() -> dict[str, Callable[[str], AnyCompany]]:
    """The class that reads each national registry."""
    return {
        "FR": FrenchCompany,
        "DK": DanishCompany,
        "FI": FinnishCompany,
        "SK": SlovakCompany,
        "LV": LatvianCompany,
        "EE": EstonianCompany,
        "GB": UKCompany,
        "RO": RomanianCompany,
        "NO": NorwegianCompany,
        "BE": BelgianCompany,
        "LU": LuxembourgCompany,
    }


def mixed_accounts_warning(kinds: dict[str, str]) -> str | None:
    """Warn when a comparison mixes group (consolidated) and single-entity (statutory) accounts.

    Example:
        >>> mixed_accounts_warning({"VINCI": "consolidated", "ACME": "statutory"})[:40]
        'Not like for like: ACME are statutory ac'
    """
    statutory = sorted(n for n, k in kinds.items() if k == "statutory")
    if not statutory or len(statutory) == len(kinds):
        return None
    return (
        f"Not like for like: {', '.join(statutory)} are statutory accounts of a single company "
        "(national registry, local GAAP), the others consolidated group accounts. A group's parent "
        "company can show figures far from the group's: look the group up by name or ticker, or ask "
        "for its consolidated accounts (consolidated=True) where the registry has them."
    )
