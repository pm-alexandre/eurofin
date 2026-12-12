"""Company lookup and access to its filings and financial statements."""

from __future__ import annotations

import logging
import re
from collections.abc import Sequence
from datetime import date
from pathlib import Path

import pandas as pd

from eurofin.checks import Issue, check_statements
from eurofin.concepts import get_item
from eurofin.exceptions import AmbiguousCompany, CompanyNotFound, NoFilingsFound
from eurofin.filing import Filing
from eurofin.sources.xbrl_filings import XbrlFilingsClient, ascii_name, fold_name
from eurofin.statements import Statement, build_statement

logger = logging.getLogger(__name__)

_LEI_RE = re.compile(r"^[A-Z0-9]{18}[0-9]{2}$")
_CLOSING_DRIFT_DAYS = 10


def _days_apart(a: date, b: date) -> int:
    """Distance between two closing dates ignoring the year (31 Dec and 2 Jan are 2 days apart)."""
    diff = abs(a.timetuple().tm_yday - b.timetuple().tm_yday)
    return min(diff, 365 - diff)


class Company:
    """A listed company, identified by its LEI on filings.xbrl.org.

    Args:
        query: Company name (or part of it, case-insensitive) or 20-character LEI.
        country: Optional ISO country code (``"FR"``) to narrow a name search.
        client: Optional client (custom cache, tests).

    Raises:
        CompanyNotFound: Nothing matches; the error lists close names when it can.
        AmbiguousCompany: Several companies match; the error lists them with their LEI.

    Example:
        >>> vinci = Company("Vinci")  # doctest: +SKIP
        >>> vinci.name, vinci.lei  # doctest: +SKIP
        ('VINCI', '213800WFQ334R8UXUG83')
    """

    def __init__(
        self, query: str, *, country: str | None = None, client: XbrlFilingsClient | None = None
    ) -> None:
        self._client = client or XbrlFilingsClient()
        self.lei, self.name = self._resolve(query.strip(), country)
        self._filings: list[Filing] | None = None

    def _resolve(self, query: str, country: str | None) -> tuple[str, str]:
        if _LEI_RE.match(query.upper()):
            entity = self._client.get_entity(query.upper())
            if entity is None:
                raise CompanyNotFound(query)
            return entity["lei"], entity["name"]

        matches = self._client.search_entities(query, country=country)
        if not matches:
            raise CompanyNotFound(query, self._suggest(query, country))
        exact = [m for m in matches if fold_name(m["name"]) == fold_name(query)]
        if len(exact) == 1:
            return exact[0]["lei"], exact[0]["name"]
        if len(matches) == 1:
            return matches[0]["lei"], matches[0]["name"]
        raise AmbiguousCompany(query, [(m["lei"], m["name"]) for m in matches])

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
            by_period: dict[str, Filing] = {}
            for attrs in self._client.list_filings(self.lei):
                if not attrs.get("json_url"):
                    continue
                filing = Filing.from_api(self.lei, attrs, self._client)
                key = filing.period_end.isoformat()
                current = by_period.get(key)
                if current is None or (filing.date_added or "") > (current.date_added or ""):
                    by_period[key] = filing
            self._filings = sorted(by_period.values(), key=lambda f: f.period_end, reverse=True)
        return list(self._filings)

    def annual_filings(self, count: int) -> list[Filing]:
        """Return the ``count`` most recent **annual** reports, one per fiscal year.

        filings.xbrl.org also holds interim reports for some companies (e.g. Novo Nordisk files
        quarterly). Each candidate is checked with :meth:`Filing.is_annual` (which downloads it);
        once the annual closing date is known, filings closing more than 10 days away from it
        are skipped without download (52/53-week years drift by a few days).

        Example:
            >>> [f.period_end for f in Company("Novo Nordisk A/S").annual_filings(2)]  # doctest: +SKIP
            [datetime.date(2025, 12, 31), datetime.date(2024, 12, 31)]
        """
        selected: list[Filing] = []
        anchor: Filing | None = None
        for filing in self.filings():
            if anchor is not None and _days_apart(filing.period_end, anchor.period_end) > _CLOSING_DRIFT_DAYS:
                logger.debug("%s: skipping %s (not an annual closing date)", self.name, filing.period_end)
                continue
            closing = filing.annual_period_end()
            if closing is None:
                logger.info("%s: skipping interim report closing on %s", self.name, filing.period_end)
                continue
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

    def financials(self, years: int = 3) -> Financials:
        """Return the financial statements of the last ``years`` annual filings.

        Args:
            years: Number of fiscal years (most recent first).

        Raises:
            NoFilingsFound: The company has no filing with an xBRL-JSON report.

        Example:
            >>> Company("Vinci").financials(years=2).income_statement()  # doctest: +SKIP
        """
        if years < 1:
            raise ValueError("years must be at least 1")
        filings = self.annual_filings(years)
        if not filings:
            raise NoFilingsFound(
                f"filings.xbrl.org has no annual report with data for {self.name} (LEI {self.lei}). "
                "Its coverage is incomplete for some countries: German companies, for example, "
                "file with the national register, which it does not collect."
            )
        if len(filings) < years:
            logger.info("%s: only %d filing(s) available out of %d requested", self.name, len(filings), years)
        return Financials(self.name, filings)

    def __repr__(self) -> str:
        return f"Company(name={self.name!r}, lei={self.lei!r})"


class Financials:
    """The three main statements of a company over several fiscal years.

    Example:
        >>> fin = Company("Vinci").financials()  # doctest: +SKIP
        >>> fin.balance_sheet().to_excel("vinci.xlsx")  # doctest: +SKIP
    """

    def __init__(self, company: str, filings: list[Filing]) -> None:
        self.company = company
        self.filings = filings

    def income_statement(self, *, include_empty: bool = False) -> Statement:
        """Income statement (duration items). See :func:`eurofin.statements.build_statement`."""
        return build_statement("income", self.company, self.filings, include_empty=include_empty)

    def balance_sheet(self, *, include_empty: bool = False) -> Statement:
        """Balance sheet at each closing date. See :func:`eurofin.statements.build_statement`."""
        return build_statement("balance", self.company, self.filings, include_empty=include_empty)

    def cash_flow(self, *, include_empty: bool = False) -> Statement:
        """Cash flow statement. See :func:`eurofin.statements.build_statement`."""
        return build_statement("cash_flow", self.company, self.filings, include_empty=include_empty)

    def check(self) -> list[Issue]:
        """Check the statements' consistency (accounting identities, signs, missing years).

        eurofin never alters reported values; this surfaces errors in the published data.

        Example:
            >>> Company("LVMH").financials().check()  # doctest: +SKIP
            [Issue(fiscal_year=2023, check='identity', message='net income = group share + ...')]
        """
        return check_statements([self.income_statement(), self.balance_sheet(), self.cash_flow()])

    def to_excel(self, path: str | Path) -> None:
        """Write the three statements to one workbook (one sheet each, plus a ``details`` sheet).

        Example:
            >>> Company("Vinci").financials().to_excel("vinci.xlsx")  # doctest: +SKIP
        """
        statements = [self.income_statement(), self.balance_sheet(), self.cash_flow()]
        with pd.ExcelWriter(path, engine="openpyxl") as writer:
            for stmt in statements:
                stmt.to_df().to_excel(writer, sheet_name=stmt.kind, index_label="item")
            details = pd.concat([s.details.assign(statement=s.kind) for s in statements], ignore_index=True)
            details.to_excel(writer, sheet_name="details", index=False)


def compare(
    companies: Sequence[str | Company],
    metric: str,
    *,
    years: int = 3,
    client: XbrlFilingsClient | None = None,
) -> pd.DataFrame:
    """Compare one line item across companies.

    Args:
        companies: Company names, LEIs or :class:`Company` objects.
        metric: Line item name, e.g. ``"revenue"`` (see :data:`eurofin.concepts.LINE_ITEMS`).
        years: Number of most recent fiscal years per company.
        client: Optional client shared by all lookups.

    Returns:
        DataFrame with one row per company and one column per fiscal year (full units, ``NaN``
        where a company does not report the item).

    Raises:
        ValueError: Unknown metric (the message suggests close names).

    Example:
        >>> compare(["Vinci", "Bouygues", "Eiffage"], "revenue")  # doctest: +SKIP
        fiscal_year          2021          2022          2023  ...
    """
    item = get_item(metric)
    client = client or XbrlFilingsClient()
    rows: dict[str, pd.Series] = {}
    for entry in companies:
        company = entry if isinstance(entry, Company) else Company(entry, client=client)
        stmt = build_statement(
            item.statement, company.name, company.annual_filings(years), include_empty=True
        )
        rows[company.name] = stmt.to_df().T[item.name]  # the item's row, as a Series indexed by year
    table = pd.DataFrame(rows).T.sort_index(axis=1)
    table.index.name = "company"
    table.columns.name = "fiscal_year"
    return table
