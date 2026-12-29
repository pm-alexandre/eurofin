"""Company lookup and access to its filings and financial statements."""

from __future__ import annotations

import logging
import math
import re
from collections.abc import Iterable, Sequence
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from html import escape
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, Protocol, Union

import pandas as pd

from eurofin._display import issues_html
from eurofin._growth import days_covered
from eurofin.charts import currency_of
from eurofin.checks import Issue, check_per_share, check_statements
from eurofin.concepts import StatementKind, metric_info
from eurofin.countries import normalise_country
from eurofin.exceptions import AmbiguousCompany, CompanyNotFound, EurofinError, NoFilingsFound
from eurofin.filing import Filing
from eurofin.full_statements import build_full_statement
from eurofin.notes import Notes
from eurofin.ratios import AccountsKind, Ratios, compute_ratios, get_ratio, is_ratio
from eurofin.sources.tickers import TickerLookup, on_exchange, split_ticker
from eurofin.sources.xbrl_filings import XbrlFilingsClient, ascii_name, core_name, fold_name
from eurofin.statements import Statement, build_statement

if TYPE_CHECKING:
    from eurofin.belgian import BelgianCompany
    from eurofin.danish import DanishCompany
    from eurofin.estonian import EstonianCompany
    from eurofin.finnish import FinnishCompany
    from eurofin.french import FrenchCompany
    from eurofin.latvian import LatvianCompany
    from eurofin.luxembourg import LuxembourgCompany
    from eurofin.norwegian import NorwegianCompany
    from eurofin.romanian import RomanianCompany
    from eurofin.slovak import SlovakCompany
    from eurofin.uk import UKCompany

logger = logging.getLogger(__name__)

_LEI_RE = re.compile(r"^[A-Z0-9]{18}[0-9]{2}$")
_CLOSING_DRIFT_DAYS = 10
_PARALLEL_COMPANIES = 4  # listed groups loaded at the same time by compare()


class StatementBuilder(Protocol):
    """Builds one statement from a company's filings (ESEF reports or INPI accounts)."""

    def __call__(
        self, kind: StatementKind, company: str, filings: Sequence[Any], *, include_empty: bool = False
    ) -> Statement: ...


def _describe_span(years: int | None, start: int | None, end: int | None) -> str:
    if start is not None and end is not None:
        return f" for {start}-{end}"
    if start is not None:
        return f" from {start}"
    if end is not None:
        return f" up to {end}"
    return ""


def _days_apart(a: date, b: date) -> int:
    """Distance between two closing dates ignoring the year (31 Dec and 2 Jan are 2 days apart)."""
    diff = abs(a.timetuple().tm_yday - b.timetuple().tm_yday)
    return min(diff, 365 - diff)


class Company:
    """A listed company, identified by its LEI on filings.xbrl.org.

    Args:
        query: Company name (or part of it, case-insensitive), 20-character LEI, or stock ticker
            (``"MC"``, ``"DG.PA"``: a Yahoo-style suffix picks the exchange).
        country: Optional ISO country code (``"FR"``) to narrow a name search.
        client: Optional client (custom cache, tests).
        tickers: Optional ticker lookup (tests).

    Raises:
        CompanyNotFound: Nothing matches; the error lists close names when it can.
        AmbiguousCompany: Several companies match; the error lists them with their LEI.

    Example:
        >>> vinci = Company("Vinci")  # doctest: +SKIP
        >>> vinci.name, vinci.lei  # doctest: +SKIP
        ('VINCI', '213800WFQ334R8UXUG83')
        >>> Company("MC.PA").name  # doctest: +SKIP
        'LVMH Moët Hennessy - Louis Vuitton'
    """

    def __init__(
        self,
        query: str,
        *,
        country: str | None = None,
        client: XbrlFilingsClient | None = None,
        tickers: TickerLookup | None = None,
    ) -> None:
        self._client = client or XbrlFilingsClient()
        self._tickers = tickers
        self.lei, self.name = self._resolve(
            query.strip(), None if country is None else normalise_country(country)
        )
        self._filings: list[Filing] | None = None
        self._versions: dict[date, list[Filing]] = {}  # every filing of a closing date, newest first

    def _resolve(self, query: str, country: str | None) -> tuple[str, str]:
        if _LEI_RE.match(query.upper()):
            entity = self._client.get_entity(query.upper())
            if entity is None:
                raise CompanyNotFound(query)
            return entity["lei"], entity["name"]

        ticker = split_ticker(query)
        # "MC.PA" is a ticker; so is "MC" typed in capitals. Otherwise, names come first.
        if ticker and (ticker[1] or (query.isupper() and len(query) <= 5)):
            hits = self._ticker_hits(*ticker)
            if len(hits) == 1:
                return hits[0]
            if ticker[1] and not hits:
                raise CompanyNotFound(query, hint=self._not_covered(*ticker))

        matches = self._client.search_entities(query, country=country)
        exact = [m for m in matches if fold_name(m["name"]) == fold_name(query)]
        if len(exact) == 1:
            return exact[0]["lei"], exact[0]["name"]
        if len(matches) == 1:
            return matches[0]["lei"], matches[0]["name"]
        # "Enel" is "ENEL - SPA" once its legal form is dropped; "Genel Energy" is not.
        core = [m for m in matches if core_name(m["name"]) == core_name(query)]
        if len(core) == 1:
            return core[0]["lei"], core[0]["name"]
        hits = self._ticker_hits(*ticker) if ticker else []
        if not matches:
            if len(hits) == 1:
                return hits[0]
            if not hits:
                hint = self._not_covered(*ticker) if ticker else None
                usual = [] if hint else self._usual_name_hits(query)
                named = [u for u in usual if u[1] == fold_name(query)]
                if len(named) == 1 or len(usual) == 1:
                    lei, _, name = (named or usual)[0]
                    return lei, name
                if usual:
                    raise AmbiguousCompany(query, [(lei, name) for lei, _, name in usual])
                raise CompanyNotFound(query, None if hint else self._suggest(query, country), hint=hint)
        listed = [(lei, f"{name} (ticker {ticker[0] if ticker else query})") for lei, name in hits]
        others = [(m["lei"], m["name"]) for m in matches if m["lei"] not in {lei for lei, _ in hits}]
        raise AmbiguousCompany(query, listed + others)

    def _usual_name_hits(self, query: str) -> list[tuple[str, str, str]]:
        """Companies covered here that Wikidata knows as ``query``: ``[(lei, folded label, name)]``.

        filings.xbrl.org only knows registered names; "Inditex" is "INDUSTRIA DE DISEÑO TEXTIL".
        """
        self._tickers = self._tickers or TickerLookup()
        hits: list[tuple[str, str, str]] = []
        for lei, label in self._tickers.by_name(query):
            entity = self._client.get_entity(lei)
            if entity is None or any(h[0] == entity["lei"] for h in hits):
                continue
            hits.append((entity["lei"], fold_name(label), entity["name"]))
        return hits

    def _ticker_hits(self, symbol: str, suffix: str | None) -> list[tuple[str, str]]:
        """Companies covered by filings.xbrl.org listed under ``symbol``: ``[(lei, name)]``."""
        self._tickers = self._tickers or TickerLookup()
        hits: dict[str, str] = {}
        for listing in self._tickers.lookup(symbol):
            if listing.lei and listing.lei not in hits and on_exchange(listing, suffix):
                entity = self._client.get_entity(listing.lei)
                if entity is not None:
                    hits[entity["lei"]] = entity["name"]
        return list(hits.items())

    def _not_covered(self, symbol: str, suffix: str | None) -> str | None:
        """Explain why a known ticker has no data (e.g. a US company), or ``None``."""
        self._tickers = self._tickers or TickerLookup()
        listings = [x for x in self._tickers.lookup(symbol) if on_exchange(x, suffix)]
        if not listings:
            return None
        names = sorted({f"{x.name} ({x.exchange})" for x in listings})
        text = f"{symbol} is the ticker of {', '.join(names[:3])}, which publishes no ESEF report: "
        if all(x.in_us for x in listings):
            return text + (
                "eurofin covers companies listed in the EU. For US companies, use EdgarTools "
                "(https://github.com/dgunning/edgartools)."
            )
        return (
            text + "eurofin covers companies listed in the EU (UK, Swiss and German issuers are not "
            "on filings.xbrl.org)."
        )

    def _suggest(self, query: str, country: str | None) -> list[str]:
        words = [w for w in re.split(r"\W+", query) if len(w) >= 3]
        if not words:
            return []
        stem = ascii_name(max(words, key=len))[:4]
        return [m["name"] for m in self._client.search_entities(stem, country=country)][:5]

    def filings(self) -> list[Filing]:
        """Return annual filings, most recent first, one per closing date.

        When a period was filed several times (e.g. a corrected version), the most recently
        added filing is kept.

        Example:
            >>> [f.fiscal_year for f in Company("Vinci").filings()]  # doctest: +SKIP
            [2025, 2024, 2023, 2022]
        """
        if self._filings is None:
            by_period: dict[date, list[Filing]] = {}
            for attrs in self._client.list_filings(self.lei):
                if attrs.get("json_url"):
                    filing = Filing.from_api(self.lei, attrs, self._client)
                    by_period.setdefault(filing.period_end, []).append(filing)
            for versions in by_period.values():  # most recently added first (stable on ties)
                versions.sort(key=lambda f: f.date_added or "", reverse=True)
            self._versions = by_period
            self._filings = sorted(
                (v[0] for v in by_period.values()), key=lambda f: f.period_end, reverse=True
            )
        return list(self._filings)

    def _own_version(self, filing: Filing) -> Filing:
        """The version of ``filing``'s closing date that names this company, when another one does.

        filings.xbrl.org sometimes lists another company's report under a LEI next to the
        company's own (PREFAB SA's 2021 report under Romgaz's, added the same day). Names alone
        cannot condemn a report ("Grupo Inditex" files for Industria de Diseño Textil), so a
        version is only passed over for one of the same date that does carry the company's name.
        """
        candidates = self._versions.get(filing.period_end, [filing])
        if len(candidates) < 2 or self._names_company(filing):
            return filing
        for candidate in candidates:
            if candidate is not filing and self._names_company(candidate):
                logger.warning(
                    "%s: filing %s for %s is %r's report; using filing %s",
                    self.name,
                    filing.id,
                    filing.period_end,
                    filing._entity_name(),
                    candidate.id,
                )
                return candidate
        return filing

    def _names_company(self, filing: Filing) -> bool:
        reporter = filing._entity_name()
        return reporter == filing.lei or same_company(self.name, reporter)

    def annual_filings(
        self, count: int | None = None, *, start: int | None = None, end: int | None = None
    ) -> list[Filing]:
        """Return annual reports, most recent first, one per fiscal year.

        Args:
            count: Maximum number of reports (the most recent ones in the range).
            start: First fiscal year wanted (inclusive).
            end: Last fiscal year wanted (inclusive).

        filings.xbrl.org also holds interim reports for some companies (e.g. Novo Nordisk files
        quarterly). Each candidate is checked with :meth:`Filing.is_annual` (which downloads it);
        once the annual closing date is known, filings closing more than 10 days away from it
        are skipped without download (52/53-week years drift by a few days).

        Example:
            >>> [f.period_end for f in Company("Novo Nordisk A/S").annual_filings(2)]  # doctest: +SKIP
            [datetime.date(2025, 12, 31), datetime.date(2024, 12, 31)]
            >>> vinci = Company("Vinci")
            >>> [f.fiscal_year for f in vinci.annual_filings(start=2022, end=2023)]  # doctest: +SKIP
            [2023, 2022]
        """
        self._prefetch(count, start, end)
        selected: list[Filing] = []
        anchor: Filing | None = None
        for filing in self.filings():
            if end is not None and filing.fiscal_year > end + 1:
                continue  # clearly after the range: not even downloaded
            if anchor is not None and _days_apart(filing.period_end, anchor.period_end) > _CLOSING_DRIFT_DAYS:
                logger.debug("%s: skipping %s (not an annual closing date)", self.name, filing.period_end)
                continue
            closing = filing.annual_period_end()
            if closing is None:
                logger.info("%s: skipping interim report closing on %s", self.name, filing.period_end)
                continue
            own = self._own_version(filing)
            if own is not filing:
                closing = own.annual_period_end()
                if closing is None:
                    continue
                filing = own
            anchor = anchor or filing  # API dates, so the drift check compares like with like
            if closing != filing.period_end:
                logger.info(
                    "%s: filing %s is dated %s but covers the year ending %s",
                    self.name,
                    filing.id,
                    filing.period_end,
                    closing,
                )
                filing = filing.model_copy(update={"period_end": closing})
            if end is not None and filing.fiscal_year > end:
                continue
            if start is not None and filing.fiscal_year < start:
                break  # filings come newest first: the rest is older still
            if any(f.fiscal_year == filing.fiscal_year for f in selected):
                logger.warning(
                    "%s: two annual reports for fiscal year %d (%s); keeping the most recent",
                    self.name,
                    filing.fiscal_year,
                    filing.period_end,
                )
                continue
            selected.append(filing)
            if len(selected) == count:
                break
        return selected

    def _prefetch(self, count: int | None, start: int | None, end: int | None) -> None:
        """Download the reports the selection will most likely open, side by side.

        :meth:`annual_filings` opens reports one at a time (it must read each to know whether
        it is annual); fetching the likely ones in parallel first saves most of the wait.
        Companies that also file interim reports (closing dates spread over the year) are left
        to the one-by-one selection, which skips interim reports without downloading them.
        """
        filings = self.filings()
        if any(_days_apart(f.period_end, filings[0].period_end) > _CLOSING_DRIFT_DAYS for f in filings):
            return
        likely = [
            f
            for f in filings
            if (end is None or f.fiscal_year <= end) and (start is None or f.fiscal_year >= start)
        ]
        if count is not None:
            likely = likely[:count]
        self._client.prefetch((f.id, f.json_url) for f in likely)

    def financials(
        self, years: int | None = None, *, start: int | None = None, end: int | None = None
    ) -> Financials:
        """Return the financial statements of several fiscal years.

        Args:
            years: Number of fiscal years, most recent first. Defaults to 3 when no ``start``
                is given; with ``start``, every year of the range is returned.
            start: First fiscal year (inclusive), e.g. ``2021``.
            end: Last fiscal year (inclusive). Defaults to the latest available.

        Raises:
            NoFilingsFound: No annual report with data in the requested years.
            ValueError: Invalid ``years`` or ``start`` after ``end``.

        Example:
            >>> Company("Vinci").financials(years=2).income_statement()  # doctest: +SKIP
            >>> Company("Vinci").financials(start=2021, end=2023).balance_sheet()  # doctest: +SKIP
        """
        if years is not None and years < 1:
            raise ValueError("years must be at least 1")
        if start is not None and end is not None and start > end:
            raise ValueError(f"start ({start}) is after end ({end})")
        if years is None and start is None:
            years = 3
        filings = self.annual_filings(years, start=start, end=end)
        if not filings:
            raise self._no_filings(_describe_span(years, start, end))
        expected = None
        if start is not None:
            last = end if end is not None else max(f.fiscal_year for f in filings)
            expected = range(start, last + 1)
        elif years is not None and len(filings) < years:
            logger.info("%s: only %d filing(s) available out of %d requested", self.name, len(filings), years)
        return Financials(self.name, filings, expected_years=expected, notes=self.outage_notes())

    def outage_notes(self) -> list[Issue]:
        """A remark when the list of reports is an old one, because filings.xbrl.org is down.

        Example:
            >>> Company("Vinci").outage_notes()  # doctest: +SKIP
            []
        """
        saved = self._client.outdated_since(self.lei)
        if saved is None:
            return []
        message = (
            f"filings.xbrl.org does not answer: {self.name}'s list of reports was saved on "
            f"{saved:%Y-%m-%d}, newer ones may be missing"
        )
        return [Issue(None, "outdated list", message)]

    def facts(self, metric: str, *, start: int | None = None, end: int | None = None) -> pd.DataFrame:
        """Return the long history of one line item, across every annual report available.

        Unlike :meth:`financials` (3 years by default), this reads all annual reports on
        filings.xbrl.org (ESEF reports exist from fiscal 2020 at best). Each year's value comes
        from that year's own report, as reported; years without a report or without the item
        are ``NaN``, never filled in.

        Args:
            metric: Line item name, e.g. ``"revenue"`` (see :data:`eurofin.concepts.LINE_ITEMS`).
            start: First fiscal year (inclusive); defaults to the oldest report.
            end: Last fiscal year (inclusive); defaults to the latest report.

        Returns:
            DataFrame indexed by ``fiscal_year`` with the columns ``value`` (full currency units,
            published sign), ``unit``, ``concept`` (XBRL concept used), ``period_start``,
            ``period_end`` and ``filing_id`` (``None`` for a year without report). ``attrs``
            holds ``company``, ``metric``, ``label`` and ``accounts``.

        Raises:
            ValueError: Unknown metric, a ratio, or ``start`` after ``end``.
            NoFilingsFound: No annual report in the requested years.

        Example:
            >>> history = Company("Vinci").facts("revenue")  # doctest: +SKIP
            >>> history.columns.tolist()  # doctest: +SKIP
            ['value', 'unit', 'concept', 'period_start', 'period_end', 'filing_id']
        """
        _check_history_args(metric, start, end)
        filings = self.annual_filings(start=start, end=end)
        if not filings:
            raise self._no_filings(_describe_span(None, start, end))
        years = [f.fiscal_year for f in filings]
        expected = _history_years(years, start, end)
        return Financials(self.name, filings, expected).history(metric)

    def annual_report(self, year: int | None = None) -> Filing:
        """The annual report of fiscal ``year`` (the latest by default).

        Raises:
            NoFilingsFound: No annual report for that year.

        Example:
            >>> Company("Vinci").annual_report(2024).viewer_url  # doctest: +SKIP
        """
        found = self.annual_filings(1, start=year, end=year)
        if not found:
            raise self._no_filings(_describe_span(None, year, year))
        return found[0]

    def notes(self, year: int | None = None) -> Notes:
        """The notes to the accounts of one annual report, as text (latest year by default).

        ESEF reports tag each note as a block of text since fiscal year 2022 (2023 for some
        countries); older reports give few or no notes.

        Example:
            >>> notes = Company("Vinci").notes()  # doctest: +SKIP
            >>> notes.search("goodwill").to_df()  # doctest: +SKIP
            >>> print(notes["income tax"])  # doctest: +SKIP
        """
        return self.annual_report(year).notes()

    def info(self) -> dict[str, str]:
        """What the latest annual report says about the company, with its LEI and country.

        Keys (when reported): ``name``, ``legal_form``, ``registered_office``, ``domicile``,
        ``country_of_incorporation``, ``principal_place_of_business``, ``activities``,
        ``parent``, ``ultimate_parent``; plus ``lei``, ``country`` and ``report``.

        Example:
            >>> Company("Vinci").info()["registered_office"]  # doctest: +SKIP
            '1973, boulevard de La Défense, 92000 Nanterre, France'
        """
        info: dict[str, str] = {"name": self.name, "lei": self.lei}
        try:
            filing = self.annual_report()
        except NoFilingsFound:
            return info
        info.update(filing.entity_info())
        if filing.country:
            info["country"] = filing.country
        info["report"] = filing.viewer_url or filing.package_link or ""
        return info

    def _no_filings(self, span: str) -> NoFilingsFound:
        return NoFilingsFound(
            f"filings.xbrl.org has no annual report with data for {self.name} (LEI {self.lei}){span}. "
            "ESEF reports exist from fiscal year 2020 (2021 in some countries), and coverage is "
            "incomplete for some countries: German companies, for example, file with the national "
            "register, which it does not collect."
        )

    def __repr__(self) -> str:
        return f"Company(name={self.name!r}, lei={self.lei!r})"


HISTORY_COLUMNS = ["value", "unit", "concept", "period_start", "period_end", "filing_id"]


def _check_history_args(metric: str, start: int | None, end: int | None) -> None:
    """Fail fast, before any download, on a ratio, an unknown metric or a reversed range."""
    if is_ratio(metric):
        raise ValueError(
            f"{metric!r} is a ratio: facts() returns reported line items. "
            "Use financials(start=...).ratios() for ratios over several years."
        )
    metric_info(metric)  # raises with suggestions
    if start is not None and end is not None and start > end:
        raise ValueError(f"start ({start}) is after end ({end})")


def _history_years(years: Sequence[int], start: int | None, end: int | None) -> range:
    """Every fiscal year of the history, so that years without a report show as ``NaN``."""
    return range(start if start is not None else min(years), (end if end is not None else max(years)) + 1)


class Financials:
    """The three main statements of a company over several fiscal years.

    Example:
        >>> fin = Company("Vinci").financials()  # doctest: +SKIP
        >>> fin.balance_sheet().to_excel("vinci.xlsx")  # doctest: +SKIP
    """

    def __init__(
        self,
        company: str,
        filings: Sequence[Any],
        expected_years: Sequence[int] | None = None,
        *,
        builder: StatementBuilder | None = None,
        notes: Sequence[Issue] = (),
        full_builder: StatementBuilder | None = None,
        accounts: AccountsKind = "consolidated",
        basis: str | None = None,
    ) -> None:
        self.company = company
        self.basis = basis  # plain-words description of the accounts, when the source has several
        self.filings = filings
        self.expected_years = expected_years  # the years asked for, to report those not found
        self._build: StatementBuilder = builder or build_statement
        self.accounts = accounts  # "consolidated" (listed group, IFRS) or "statutory" (French entity)
        # Every line as presented; only ESEF reports carry a presentation (default when builder is None).
        self._build_full: StatementBuilder | None = full_builder or (
            None if builder else build_full_statement
        )
        self._notes = list(notes)  # source-specific remarks (confidential accounts...), shown by check()

    def income_statement(self, *, include_empty: bool = False, full: bool = False) -> Statement:
        """Income statement (flows of each fiscal year).

        Args:
            include_empty: Keep lines with no value in any year.
            full: Every line as the company presents it (labels, order, subtotals) instead of
                the normalised items. Listed companies only.
        """
        return self._statement("income", include_empty=include_empty, full=full)

    def balance_sheet(self, *, include_empty: bool = False, full: bool = False) -> Statement:
        """Balance sheet at each closing date.

        Args:
            include_empty: Keep lines with no value in any year.
            full: Every line as the company presents it (labels, order, subtotals) instead of
                the normalised items. Listed companies only.
        """
        return self._statement("balance", include_empty=include_empty, full=full)

    def cash_flow(self, *, include_empty: bool = False, full: bool = False) -> Statement:
        """Cash flow statement (empty for French statutory accounts, which have none).

        Args:
            include_empty: Keep lines with no value in any year.
            full: Every line as the company presents it (labels, order, subtotals) instead of
                the normalised items. Listed companies only.
        """
        return self._statement("cash_flow", include_empty=include_empty, full=full)

    def ratios(self) -> Ratios:
        """Financial ratios for each fiscal year (margins, returns, structure, cash flow).

        Each ratio is a fixed formula over the normalised statements (see ``.formulas``) and is
        ``NaN`` when an input is not reported. Percentages are fractions (``0.12`` = 12 %).

        Example:
            >>> Company("Vinci").financials().ratios().to_df().loc["operating_margin"]  # doctest: +SKIP
            fiscal_year
            2023    0.122...
        """
        statements = [self.income_statement(), self.balance_sheet(), self.cash_flow()]
        return compute_ratios(self.company, statements, self.accounts)

    def _statement(self, kind: StatementKind, *, include_empty: bool, full: bool) -> Statement:
        if not full:
            return self._build(kind, self.company, self.filings, include_empty=include_empty)
        if self._build_full is None:
            raise EurofinError(
                "Full statements are available for listed companies (ESEF reports) only for now."
            )
        return self._build_full(kind, self.company, self.filings, include_empty=include_empty)

    def history(self, metric: str) -> pd.DataFrame:
        """One line item over every fiscal year of these financials, with its provenance.

        Years asked for but without accounts, and years whose accounts do not report the item,
        are ``NaN`` (``filing_id`` tells them apart: ``None`` when there are no accounts).

        Args:
            metric: Line item name, e.g. ``"revenue"``.

        Returns:
            DataFrame indexed by ``fiscal_year``: ``value``, ``unit``, ``concept``,
            ``period_start``, ``period_end``, ``filing_id``.

        Raises:
            ValueError: Unknown metric, a ratio, or an item these accounts do not have (an IFRS
                item for French statutory accounts, or the reverse).

        Example:
            >>> Company("Vinci").financials(start=2021).history("net_income")  # doctest: +SKIP
        """
        _check_history_args(metric, None, None)
        name, label, kind, _ = metric_info(metric)
        stmt = self._statement(kind, include_empty=True, full=False)
        table = stmt.to_df()
        if name not in table.index:
            raise ValueError(f"{name!r} is not a line item of {self.accounts} accounts ({self.company}).")
        by_year = {f.fiscal_year: f for f in self.filings}
        years = sorted({*by_year, *(self.expected_years or [])})
        found = stmt.details[stmt.details["item"] == name].set_index("fiscal_year")
        rows = []
        for year in years:
            filing = by_year.get(year)
            fact = found.loc[year] if year in found.index else None
            rows.append(
                {
                    "value": float(fact["value"]) if fact is not None else math.nan,
                    "unit": fact["unit"] if fact is not None else None,
                    "concept": fact["concept"] if fact is not None else None,
                    "period_start": fact["period_start"] if fact is not None else None,
                    "period_end": fact["period_end"]
                    if fact is not None
                    else getattr(filing, "period_end", None),
                    "filing_id": filing.id if filing is not None else None,
                }
            )
        frame = pd.DataFrame(rows, index=pd.Index(years, name="fiscal_year"), columns=HISTORY_COLUMNS)
        frame["value"] = frame["value"].astype(float)
        for column in HISTORY_COLUMNS[1:]:  # None, not NaN, where there is no fact or no filing
            frame[column] = frame[column].astype(object).where(frame[column].notna(), None)
        frame.attrs.update(company=self.company, metric=name, label=label, accounts=self.accounts)
        return frame

    def check(self) -> list[Issue]:
        """Check the statements' consistency (accounting identities, signs, missing years).

        eurofin never alters reported values; this surfaces errors in the published data.

        Example:
            >>> Company("LVMH").financials().check()  # doctest: +SKIP
            [Issue(fiscal_year=2023, check='identity', message='net income = group share + ...')]
        """
        statements = [self.income_statement(), self.balance_sheet(), self.cash_flow()]
        reports = [f for f in self.filings if isinstance(f, Filing)]  # XBRL reports of listed groups
        return (
            self._notes
            + check_statements(statements, expected_years=self.expected_years)
            + check_per_share(reports)
        )

    def to_excel(self, path: str | Path, *, millions: bool = False, full: bool = False) -> None:
        """Write the three statements to one workbook (one sheet each, plus a ``details`` sheet).

        Args:
            path: Destination ``.xlsx`` file.
            millions: Amounts in millions (per-share items unchanged); ``details`` stays in full units.
            full: Every line as presented by the company (listed companies only).

        Example:
            >>> Company("Vinci").financials().to_excel("vinci.xlsx", millions=True)  # doctest: +SKIP
        """
        statements = [
            self.income_statement(full=full),
            self.balance_sheet(full=full),
            self.cash_flow(full=full),
        ]
        with pd.ExcelWriter(path, engine="openpyxl") as writer:
            for stmt in statements:
                stmt.to_df(millions=millions).to_excel(writer, sheet_name=stmt.kind, index_label="item")
            details = pd.concat([s.details.assign(statement=s.kind) for s in statements], ignore_index=True)
            details.to_excel(writer, sheet_name="details", index=False)

    def _accounts_label(self) -> str:
        return self.basis or (
            "consolidated accounts" if self.accounts == "consolidated" else "statutory accounts"
        )

    def __repr__(self) -> str:
        years = sorted({f.fiscal_year for f in self.filings})
        span = f"{years[0]}-{years[-1]}" if len(years) > 1 else str(years[0]) if years else "no year"
        return f"<Financials {self.company}, {span}, {self._accounts_label()}>"

    def _repr_html_(self) -> str:
        """The three statements and the notes on the data, for Jupyter notebooks."""
        parts = [f'<p class="eurofin-caption">Accounts: {escape(self._accounts_label())}.</p>']
        parts += [s._repr_html_() for s in (self.income_statement(), self.balance_sheet(), self.cash_flow())]
        parts.append(issues_html(self.check()))
        return "".join(parts)


# Words that say nothing about which company a name is: legal forms and generic words.
_GENERIC_WORDS = frozenset(
    [
        "sa",
        "nv",
        "bv",
        "ag",
        "se",
        "ab",
        "as",
        "asa",
        "oyj",
        "oy",
        "plc",
        "spa",
        "srl",
        "sas",
        "sca",
        "kgaa",
        "gmbh",
        "ltd",
        "inc",
        "corp",
        "co",
        "the",
        "and",
        "of",
        "de",
        "des",
        "du",
        "la",
        "le",
        "et",
        "der",
        "und",
        "group",
        "groupe",
        "grupp",
        "gruppe",
        "grupa",
        "grupo",
        "holding",
        "holdings",
        "company",
        "societe",
        "societa",
        "sociedad",
        "sociedade",
        "spolka",
        "public",
        "limited",
        "anonyme",
        "anonima",
        "naamloze",
        "vennootschap",
        "aktiengesellschaft",
        "aktieselskab",
        "aktiebolag",
        "publ",
        "nationala",
        "national",
        "international",
    ]
)


def same_company(registered: str, reported: str) -> bool:
    """Whether the name a report gives its company can be the company registered under the LEI.

    filings.xbrl.org occasionally lists another company's report under a LEI (Romgaz's 2021
    entry is PREFAB SA's report). Names differ legitimately (abbreviations, legal forms, "Renault"
    and "Renault Group"), so only names sharing no distinctive word at all count as different;
    even then the name may be an acronym ("Grupo Inditex"), so this alone never discards a report.

    Example:
        >>> same_company('SOCIETATEA NATIONALA DE GAZE NATURALE "ROMGAZ" SA', "S.N.G.N. ROMGAZ S.A.")
        True
        >>> same_company('SOCIETATEA NATIONALA DE GAZE NATURALE "ROMGAZ" SA', "PREFAB SA")
        False
    """

    def words(name: str) -> set[str]:
        found = re.findall(r"[a-z0-9]+", ascii_name(name).lower())
        return {w for w in found if len(w) >= 3 and w not in _GENERIC_WORDS}

    mine, theirs = words(registered), words(reported)
    if not mine or not theirs:  # nothing distinctive to compare (or no name in the report)
        return True
    if mine & theirs:
        return True
    squeezed = (re.sub(r"[^a-z0-9]", "", ascii_name(n).lower()) for n in (registered, reported))
    whole_registered, whole_reported = squeezed
    # "LVMH" vs "LVMH Moet Hennessy", "S.N.G.N." vs "Societatea Nationala de Gaze Naturale" initials
    return any(w in whole_reported for w in mine) or any(w in whole_registered for w in theirs)


AnyCompany = Union[
    "Company",
    "FrenchCompany",
    "DanishCompany",
    "FinnishCompany",
    "SlovakCompany",
    "LatvianCompany",
    "EstonianCompany",
    "UKCompany",
    "RomanianCompany",
    "NorwegianCompany",
    "BelgianCompany",
    "LuxembourgCompany",
]


def load_financials(
    company: AnyCompany,
    years: int | None = None,
    *,
    start: int | None = None,
    end: int | None = None,
    consolidated: bool = False,
) -> Financials:
    """A company's financials; with ``consolidated=True``, its group accounts.

    Listed companies always give consolidated accounts; French (INPI) and Latvian companies give
    them on request; other national registries hold only the company's own accounts.

    Raises:
        ValueError: ``consolidated`` asked for a source that has no group accounts.

    Example:
        >>> load_financials(FrenchCompany("855200887"), consolidated=True)  # doctest: +SKIP
    """
    from eurofin.belgian import BelgianCompany
    from eurofin.estonian import EstonianCompany
    from eurofin.french import FrenchCompany  # french.py builds on this module
    from eurofin.latvian import LatvianCompany
    from eurofin.luxembourg import LuxembourgCompany
    from eurofin.norwegian import NorwegianCompany
    from eurofin.uk import UKCompany

    if isinstance(
        company,
        (
            FrenchCompany,
            LatvianCompany,
            EstonianCompany,
            UKCompany,
            NorwegianCompany,
            BelgianCompany,
            LuxembourgCompany,
        ),
    ):
        return company.financials(years, start=start, end=end, consolidated=consolidated)
    if consolidated and not isinstance(company, Company):
        raise ValueError(_NO_GROUP_ACCOUNTS.format(name=company.name))
    return company.financials(years, start=start, end=end)


def load_report(company: AnyCompany, year: int | None = None, *, consolidated: bool = False) -> Filing:
    """The XBRL report of fiscal ``year`` (the latest by default), to query its raw facts.

    Listed companies (ESEF), Danish, Finnish and UK companies file XBRL reports. French, Slovak,
    Latvian and Estonian registries publish form lines instead: their values and the line behind
    each are in ``statement.details``.

    Raises:
        ValueError: The company's registry publishes no XBRL report.
        NoFilingsFound: No report for that year.

    Example:
        >>> load_report(Company("Vinci"), 2024).query("revenue")  # doctest: +SKIP
    """
    fin = (
        load_financials(company, start=year, end=year, consolidated=consolidated)
        if year
        else (load_financials(company, 1, consolidated=consolidated))
    )
    reports = [f for f in fin.filings if isinstance(f, Filing)]
    if fin.filings and not reports:
        raise ValueError(
            f"{company.name}: raw facts exist only in XBRL reports (listed companies, Danish, "
            "Finnish and UK companies). This registry publishes form lines instead: see each "
            "statement's details (the line behind every value)."
        )
    with_facts = [f for f in reports if f.fiscal_year == year] if year else reports
    if not with_facts:
        raise NoFilingsFound(f"{company.name}: no report for fiscal year {year}.")
    return max(with_facts, key=lambda f: f.fiscal_year)


def load_facts(
    company: AnyCompany,
    metric: str,
    *,
    start: int | None = None,
    end: int | None = None,
    consolidated: bool = False,
) -> pd.DataFrame:
    """Long history of one item (see :meth:`Company.facts`); group accounts with ``consolidated``.

    Example:
        >>> load_facts(FrenchCompany("855200887"), "revenue", consolidated=True)  # doctest: +SKIP
    """
    from eurofin.belgian import BelgianCompany
    from eurofin.estonian import EstonianCompany
    from eurofin.french import FrenchCompany  # french.py builds on this module
    from eurofin.latvian import LatvianCompany
    from eurofin.luxembourg import LuxembourgCompany
    from eurofin.norwegian import NorwegianCompany
    from eurofin.uk import UKCompany

    if isinstance(
        company,
        (
            FrenchCompany,
            LatvianCompany,
            EstonianCompany,
            UKCompany,
            NorwegianCompany,
            BelgianCompany,
            LuxembourgCompany,
        ),
    ):
        return company.facts(metric, start=start, end=end, consolidated=consolidated)
    if consolidated and not isinstance(company, Company):
        raise ValueError(_NO_GROUP_ACCOUNTS.format(name=company.name))
    return company.facts(metric, start=start, end=end)


_NO_GROUP_ACCOUNTS = (
    "{name}: consolidated accounts are available for listed companies and for French (INPI), "
    "Latvian, Estonian, UK and Norwegian companies; this registry holds only the company's own "
    "accounts. Remove the consolidated option."
)


def compare(
    companies: Sequence[
        str
        | Company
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
    ],
    metric: str,
    *,
    years: int | None = None,
    start: int | None = None,
    end: int | None = None,
    source: Literal[
        "auto", "esef", "inpi", "dk", "fi", "sk", "lv", "ee", "gb", "ro", "no", "be", "lu"
    ] = "auto",
    client: XbrlFilingsClient | None = None,
    consolidated: bool = False,
) -> pd.DataFrame:
    """Compare one line item across companies.

    Args:
        companies: Company names, LEIs, SIRENs, :class:`Company` or ``FrenchCompany`` objects.
        metric: Line item name, e.g. ``"revenue"`` (see :data:`eurofin.concepts.LINE_ITEMS`), or
            ratio name, e.g. ``"operating_margin"`` (see :data:`eurofin.ratios.RATIOS`).
        years: Number of most recent fiscal years per company (default 3 when no ``start``).
        start: First fiscal year (inclusive).
        end: Last fiscal year (inclusive).
        source: ``"auto"`` (SIREN: INPI, otherwise listed companies), ``"esef"`` or ``"inpi"``.
        client: Optional client shared by listed-company lookups.
        consolidated: Group accounts for French companies too (INPI consolidated accounts), so
            that they compare with listed groups.

    Returns:
        DataFrame with one row per company and one column per fiscal year (full units, ``NaN``
        where a company does not report the item).

    Raises:
        ValueError: Unknown metric (the message suggests close names).
        NoFilingsFound: A company has no accounts for the request.

    Note:
        Listed companies give consolidated group accounts (IFRS); SIRENs give the statutory
        accounts of one French legal entity. ``table.attrs["accounts"]`` says which is which:
        do not compare the two kinds as if they were alike.

    Example:
        >>> compare(["Vinci", "Inditex", "Stellantis"], "revenue")  # doctest: +SKIP
        fiscal_year          2021          2022          2023  ...
        >>> compare(["Vinci", "Airbus"], "net_income", start=2022, end=2024)  # doctest: +SKIP
    """
    if years is None and start is None:
        years = 3
    kind: StatementKind | None
    if is_ratio(metric):
        name, kind = metric, None
    else:
        name, _, kind, _ = metric_info(metric)
    client = client or XbrlFilingsClient()
    from eurofin.french import open_company  # french.py builds on this module

    opened = [
        open_company(entry, source=source, esef_client=client) if isinstance(entry, str) else entry
        for entry in companies
    ]

    def column(company: Any) -> tuple[str, pd.Series, list[str], dict[int, int]]:
        """The accounts kind, the metric's values by fiscal year, their currencies, days covered."""
        fin = load_financials(company, years, start=start, end=end, consolidated=consolidated)
        units: Iterable[Any]
        lengths: dict[int, int] = {}
        if kind is None:
            get_ratio(metric, fin.accounts)  # raises if the ratio does not apply to these accounts
            table_t = fin.ratios().to_df().T
            units = fin.income_statement().details.get("unit", [])
        else:
            builders = {
                "income": fin.income_statement,
                "balance": fin.balance_sheet,
                "cash_flow": fin.cash_flow,
            }
            statement = builders[kind](include_empty=True)
            table_t = statement.to_df().T
            details = statement.details
            units = details.loc[details["item"] == name, "unit"] if len(details) else []
            if len(details):
                lengths = days_covered(details[details["item"] == name].set_index("fiscal_year"))
        values = table_t[name] if name in table_t else pd.Series(dtype=float)
        return fin.accounts, values, currency_of(list(units)), lengths

    # Listed groups are loaded side by side (their reports download slowly, one server, polite
    # spacing kept by the shared client); national registries stay one at a time.
    with ThreadPoolExecutor(max_workers=_PARALLEL_COMPANIES, thread_name_prefix="eurofin") as pool:
        pending = {i: pool.submit(column, c) for i, c in enumerate(opened) if isinstance(c, Company)}
        results = [pending[i].result() if i in pending else column(c) for i, c in enumerate(opened)]

    rows: dict[str, pd.Series] = {}
    kinds: dict[str, str] = {}
    currencies: dict[str, list[str]] = {}
    periods: dict[str, dict[int, int]] = {}
    for company, (accounts, values, codes, lengths) in zip(opened, results, strict=True):
        label = company.name
        if label in rows:  # e.g. a listed group and its parent company (SIREN) share one name
            if kinds.get(label) != accounts:
                earlier = kinds.pop(label)
                rows[f"{label} ({earlier})"] = rows.pop(label)
                kinds[f"{label} ({earlier})"] = earlier
                currencies[f"{label} ({earlier})"] = currencies.pop(label)
                periods[f"{label} ({earlier})"] = periods.pop(label)
                label = f"{label} ({accounts})"
            else:
                label = f"{label} #{sum(1 for k in rows if k.startswith(label)) + 1}"
        rows[label] = values
        kinds[label] = accounts
        currencies[label] = codes
        periods[label] = lengths
    table = pd.DataFrame(rows).T
    if start is not None:  # every requested year gets a column, even if nobody reported it
        last = end if end is not None else max([*table.columns, start])
        table = table.reindex(columns=sorted({*table.columns, *range(start, last + 1)}))
    table = table.sort_index(axis=1)
    table.index.name = "company"
    outages = [note for c in opened if isinstance(c, Company) for note in c.outage_notes()]
    table.attrs["warnings"] = [str(note) for note in outages]
    table.attrs["accounts"] = kinds  # "consolidated" (group, IFRS) or "statutory" (one French entity)
    table.attrs["currencies"] = currencies  # {company: ["EUR"]}, not converted
    table.attrs["periods"] = periods  # {company: {2024: 366}}: days covered, for flows only
    table.attrs["metric"] = name
    table.columns.name = "fiscal_year"
    return table
