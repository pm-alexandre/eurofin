"""UK companies, from the accounts they file with Companies House (iXBRL).

Looked up by company number, always with an explicit country like every national number other
than a SIREN: ``UKCompany("00445790")``, ``open_company("GB:00445790")`` or, on the command line,
``eurofin show GB:00445790``. Needs a free Companies House API key in ``CH_API_KEY``.

Every company files accounts with Companies House; since the 2010s nearly all are iXBRL, whose
tagged figures are read here. Small companies may file only a balance sheet ("filleted"
accounts, micro-entity accounts); medium and large ones also file an income statement.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from typing import Any

import pandas as pd
from pydantic import PrivateAttr

from eurofin.checks import Issue
from eurofin.company import Financials, _check_history_args, _describe_span, _history_years
from eurofin.concepts import UK_LINE_ITEMS, StatementKind
from eurofin.exceptions import NoFilingsFound
from eurofin.filing import Fact, Filing
from eurofin.sources.companies_house import (
    PUBLIC_PAGE,
    CompaniesHouseClient,
    UKAccountsDocument,
    normalise_company_number,
)
from eurofin.statements import Statement, build_statement

logger = logging.getLogger(__name__)

BASIS_LABEL = "statutory accounts of the company itself (UK GAAP, as filed with Companies House)"
_MATURITY = "uk:MaturitiesOrExpirationPeriodsDimension"
# Dimensions that only restate the maturity (current or non-current financial instruments).
_REDUNDANT = {"uk:FinancialInstrumentCurrentNon-currentDimension"}
_MATURITIES = {"uk:WithinOneYear": "WithinOneYear", "uk:AfterOneYear": "AfterOneYear"}


def main_facts(facts: list[Fact]) -> list[Fact]:
    """The facts of the main statements, with creditors named by maturity.

    Non-dimensional facts are kept as they are. Creditors are reported with a maturity
    dimension (due within one year, after one year): those facts are kept under
    ``uk:Creditors[WithinOneYear]`` and ``uk:Creditors[AfterOneYear]`` without dimension, so the
    statements can read them; every other dimensional fact keeps its dimensions.
    """
    result = []
    for fact in facts:
        dims = {k: v for k, v in fact.dimensions.items() if k not in _REDUNDANT}
        if fact.concept == "uk:Creditors" and set(dims) == {_MATURITY} and dims[_MATURITY] in _MATURITIES:
            result.append(
                Fact(
                    concept=f"uk:Creditors[{_MATURITIES[dims[_MATURITY]]}]",
                    value=fact.value,
                    unit=fact.unit,
                    decimals=fact.decimals,
                    period_start=fact.period_start,
                    period_end=fact.period_end,
                )
            )
        else:
            result.append(fact)
    return result


class UKFiling(Filing):
    """One set of accounts filed with Companies House (facts read from its iXBRL document)."""

    _document: UKAccountsDocument | None = PrivateAttr(default=None)
    _ch: CompaniesHouseClient | None = PrivateAttr(default=None)
    _pdf_only: bool = PrivateAttr(default=False)

    @classmethod
    def from_document(cls, document: UKAccountsDocument, client: CompaniesHouseClient) -> UKFiling:
        filing = cls(
            id=document.transaction_id,
            lei=document.number,
            period_end=document.made_up_to,
            country="GB",
            json_url=document.metadata_url or "",
            viewer_url=PUBLIC_PAGE.format(number=document.number) + "/filing-history",
        )
        filing._document, filing._ch = document, client
        return filing

    @property
    def document(self) -> UKAccountsDocument:
        assert self._document is not None
        return self._document

    def facts(self) -> list[Fact]:
        if self._facts is None:
            assert self._ch is not None
            loaded = self._ch.facts(self.document)
            self._pdf_only = loaded is None
            self._facts = main_facts(loaded or [])
        return self._facts

    @property
    def pdf_only(self) -> bool:
        """True if these accounts were filed as PDF only (no figures to read)."""
        self.facts()
        return self._pdf_only


def build_uk_statement(
    kind: StatementKind, company: str, filings: Sequence[Any], *, include_empty: bool = False
) -> Statement:
    """Build a statement from UK accounts (one column per fiscal year).

    Example:
        >>> filings = UKCompany("00445790").annual_accounts(3)  # doctest: +SKIP
        >>> build_uk_statement("balance", "TESCO PLC", filings)  # doctest: +SKIP
    """
    return build_statement(kind, company, filings, include_empty=include_empty, items=UK_LINE_ITEMS)


def _net_current_assets_issue(filing: UKFiling) -> list[Issue]:
    """Net current assets should be current assets (plus prepayments shown apart) less creditors
    due within one year; a filing tagged without its minus sign breaks this."""
    values = {}
    for concept in (
        "uk:CurrentAssets",
        "uk:Creditors[WithinOneYear]",
        "uk:NetCurrentAssetsLiabilities",
        "uk:PrepaymentsAccruedIncomeNotExpressedWithinCurrentAssetSubtotal",
    ):
        fact = filing.fact(concept, instant=True)
        if fact is not None and isinstance(fact.value, float):
            values[concept] = fact.value
    needed = ("uk:CurrentAssets", "uk:Creditors[WithinOneYear]", "uk:NetCurrentAssetsLiabilities")
    if not all(c in values for c in needed):
        return []
    expected = (
        values["uk:CurrentAssets"]
        + values.get("uk:PrepaymentsAccruedIncomeNotExpressedWithinCurrentAssetSubtotal", 0.0)
        - values["uk:Creditors[WithinOneYear]"]
    )
    tagged = values["uk:NetCurrentAssetsLiabilities"]
    if abs(expected - tagged) <= 1:
        return []
    return [
        Issue(
            filing.fiscal_year,
            "net current assets",
            f"net current assets as tagged ({tagged:,.0f}) differ from current assets less creditors "
            f"due within one year ({expected:,.0f}): a sign may be missing in the filing; shown as filed",
        )
    ]


class UKCompany:
    """A UK company, by Companies House number (accounts filed as iXBRL).

    Example:
        >>> company = UKCompany("00445790")  # doctest: +SKIP
        >>> company.financials().balance_sheet()  # doctest: +SKIP
    """

    def __init__(self, number: str, *, client: CompaniesHouseClient | None = None) -> None:
        self.number = normalise_company_number(number)
        self._client = client or CompaniesHouseClient()
        self._profile: dict[str, Any] | None = None
        self._filings: list[UKFiling] | None = None

    @property
    def name(self) -> str:
        """Registered name."""
        if self._profile is None:
            self._profile = self._client.profile(self.number)
        return str(self._profile.get("company_name") or f"company {self.number}")

    @property
    def source_url(self) -> str:
        """The company's public page on Companies House."""
        return PUBLIC_PAGE.format(number=self.number)

    def accounts(self) -> list[UKFiling]:
        """Every accounts filing, oldest first (figures are read on first use)."""
        if self._filings is None:
            documents = self._client.accounts_filings(self.number)
            self._filings = [UKFiling.from_document(d, self._client) for d in documents]
        return list(self._filings)

    def annual_accounts(
        self, count: int | None = None, *, start: int | None = None, end: int | None = None
    ) -> list[UKFiling]:
        """Accounts, one per fiscal year (the latest filed wins, e.g. amended accounts), newest first.

        Example:
            >>> [f.fiscal_year for f in UKCompany("00445790").annual_accounts(2)]  # doctest: +SKIP
        """
        by_year = {f.fiscal_year: f for f in self.accounts()}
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
            NoFilingsFound: No accounts filed for the request.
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
        """Long history of one line item across every accounts filing.

        Example:
            >>> UKCompany("00445790").facts("total_equity")["value"]  # doctest: +SKIP
        """
        _check_history_args(metric, start, end)
        filings = self.annual_accounts(start=start, end=end)
        if not filings:
            raise self._none_found(_describe_span(None, start, end))
        expected = _history_years([f.fiscal_year for f in filings], start, end)
        return self._financials(filings, expected).history(metric)

    def _financials(self, filings: list[UKFiling], expected: Sequence[int] | None) -> Financials:
        notes = []
        for f in sorted(filings, key=lambda f: f.fiscal_year):
            if f.pdf_only:
                notes.append(Issue(f.fiscal_year, "PDF only", "accounts filed as PDF: no figures to read"))
                continue
            equity = f.fact("uk:Equity", instant=True)
            net_assets = f.fact("uk:NetAssetsLiabilities", instant=True)
            if (
                equity is not None
                and net_assets is not None
                and isinstance(equity.value, float)
                and isinstance(net_assets.value, float)
                and abs(equity.value - net_assets.value) > 1
            ):
                notes.append(
                    Issue(
                        f.fiscal_year,
                        "equity",
                        f"capital and reserves ({equity.value:,.0f}) differ from net assets "
                        f"({net_assets.value:,.0f}) as tagged: both are shown as filed",
                    )
                )
            notes.extend(_net_current_assets_issue(f))
            if (
                f.fact("uk:ProfitLoss", instant=False) is None
                and f.fact("uk:TurnoverRevenue", instant=False) is None
            ):
                notes.append(
                    Issue(
                        f.fiscal_year,
                        "no income statement",
                        f"{f.document.kind or 'these'} accounts include no income statement "
                        "(small companies may file a balance sheet only)",
                    )
                )
        return Financials(
            self.name,
            filings,
            expected,
            builder=build_uk_statement,
            notes=notes,
            accounts="statutory",
            basis=BASIS_LABEL,
        )

    def _none_found(self, span: str) -> NoFilingsFound:
        return NoFilingsFound(f"Companies House has no accounts filed by company {self.number}{span}.")

    def __repr__(self) -> str:
        return f"UKCompany(number={self.number!r})"
