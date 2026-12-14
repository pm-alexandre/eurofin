"""UK companies, from the accounts they file with Companies House (iXBRL).

Looked up by company number, always with an explicit country like every national number other
than a SIREN: ``UKCompany("00445790")``, ``open_company("GB:00445790")`` or, on the command line,
``eurofin show GB:00445790``. Needs a free Companies House API key in ``CH_API_KEY``.

Every company files accounts with Companies House; since the 2010s nearly all are iXBRL, whose
tagged figures are read here. Small companies may file only a balance sheet ("filleted"
accounts, micro-entity accounts); medium and large ones also file an income statement.
"""

from __future__ import annotations

import dataclasses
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
GROUP_BASIS_LABEL = "consolidated accounts of the group (UK GAAP, as filed with Companies House)"
# Group accounts tag the group's figures with this dimension; the parent's own are dimensionless.
_GROUP = "uk-bus:GroupCompanyDataDimension"
_CONSOLIDATED = "uk-bus:Consolidated"
_MATURITY = "uk:MaturitiesOrExpirationPeriodsDimension"
_INSTRUMENT = "uk:FinancialInstrumentCurrentNon-currentDimension"
# Creditors are one concept split by a dimension. Filers use either axis (or both): the maturity
# ("falling due within one year") or the current / non-current axis, which in the UK formats
# means the same. Order = preference when a filing tags both.
_SPLITS = (
    (_MATURITY, {"uk:WithinOneYear": "WithinOneYear", "uk:AfterOneYear": "AfterOneYear"}),
    (
        _INSTRUMENT,
        {
            "uk:CurrentFinancialInstruments": "WithinOneYear",
            "uk:Non-currentFinancialInstruments": "AfterOneYear",
        },
    ),
)
_WITHIN = "uk:Creditors[WithinOneYear]"


def main_facts(facts: list[Fact], *, consolidated: bool = False) -> list[Fact]:
    """The facts of the main statements, with creditors named by maturity.

    Non-dimensional facts are kept as they are. Creditors are one concept split by a dimension:
    the maturity (``uk:WithinOneYear``, ``uk:AfterOneYear``) or, for many filers, the current /
    non-current axis, which in the UK formats means the same (on a day of filings, "current"
    creditors equal current assets less net current assets in 1,171 of 1,173 cases). Those
    facts are added as ``uk:Creditors[WithinOneYear]`` and ``uk:Creditors[AfterOneYear]`` without
    dimension, the maturity axis winning when a filing tags both. Creditors tagged with no
    dimension at all are ambiguous (due within one year, or all creditors): they are read as due
    within one year only when the filing's own totals say so (current assets, plus prepayments
    shown apart, less them equal net current assets). Every other fact is kept as it is.

    With ``consolidated``, only the group's figures (tagged ``uk-bus:Consolidated`` in group
    accounts) are kept, read as if they had no group dimension; accounts that are not group
    accounts then give no facts at all.
    """
    kept = []
    for fact in facts:
        if consolidated:
            if fact.dimensions.get(_GROUP) != _CONSOLIDATED:
                continue
            fact = dataclasses.replace(
                fact, dimensions={k: v for k, v in fact.dimensions.items() if k != _GROUP}
            )
        kept.append(fact)
    split: dict[tuple[str, Any], Fact] = {}  # (concept, period end) -> creditors fact
    for axis, members in _SPLITS:
        found: dict[tuple[str, Any], Fact] = {}
        for fact in kept:
            if fact.concept != "uk:Creditors" or not fact.dimensions:
                continue
            dims = fact.dimensions
            if axis == _MATURITY:  # the current / non-current axis may restate the maturity
                dims = {k: v for k, v in dims.items() if k != _INSTRUMENT}
            if set(dims) == {axis} and dims[axis] in members:
                concept = f"uk:Creditors[{members[dims[axis]]}]"
                found.setdefault((concept, fact.period_end), _undimensioned(fact, concept))
        for key, fact in found.items():
            split.setdefault(key, fact)
    for fact in kept:
        if (
            fact.concept == "uk:Creditors"
            and not fact.dimensions
            and (_WITHIN, fact.period_end) not in split
            and _confirmed_within_one_year(kept, fact)
        ):
            split[(_WITHIN, fact.period_end)] = _undimensioned(fact, _WITHIN)
    return kept + list(split.values())


def _undimensioned(fact: Fact, concept: str) -> Fact:
    return Fact(
        concept=concept,
        value=fact.value,
        unit=fact.unit,
        decimals=fact.decimals,
        period_start=fact.period_start,
        period_end=fact.period_end,
    )


def _confirmed_within_one_year(facts: list[Fact], creditors: Fact) -> bool:
    """True if current assets (plus prepayments shown apart) less ``creditors`` give net current assets."""

    def value(concept: str) -> float | None:
        for fact in facts:
            if (
                fact.concept == concept
                and not fact.dimensions
                and fact.period_end == creditors.period_end
                and isinstance(fact.value, float)
            ):
                return fact.value
        return None

    current, net = value("uk:CurrentAssets"), value("uk:NetCurrentAssetsLiabilities")
    if current is None or net is None or not isinstance(creditors.value, float):
        return False
    prepayments = value("uk:PrepaymentsAccruedIncomeNotExpressedWithinCurrentAssetSubtotal") or 0.0
    return abs(current + prepayments - creditors.value - net) <= 1


class UKFiling(Filing):
    """One set of accounts filed with Companies House (facts read from its iXBRL document)."""

    _document: UKAccountsDocument | None = PrivateAttr(default=None)
    _ch: CompaniesHouseClient | None = PrivateAttr(default=None)
    _pdf_only: bool = PrivateAttr(default=False)
    _consolidated: bool = PrivateAttr(default=False)

    @classmethod
    def from_document(
        cls, document: UKAccountsDocument, client: CompaniesHouseClient, *, consolidated: bool = False
    ) -> UKFiling:
        filing = cls(
            id=document.transaction_id,
            lei=document.number,
            period_end=document.made_up_to,
            country="GB",
            json_url=document.metadata_url or "",
            viewer_url=PUBLIC_PAGE.format(number=document.number) + "/filing-history",
        )
        filing._document, filing._ch, filing._consolidated = document, client, consolidated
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
            self._facts = main_facts(loaded or [], consolidated=self._consolidated)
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
        self._filings: dict[bool, list[UKFiling]] = {}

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

    def accounts(self, *, consolidated: bool = False) -> list[UKFiling]:
        """Every accounts filing, oldest first (figures are read on first use).

        With ``consolidated``, the filings read the group's figures (none for accounts that are
        not group accounts).
        """
        if consolidated not in self._filings:
            documents = self._client.accounts_filings(self.number)
            self._filings[consolidated] = [
                UKFiling.from_document(d, self._client, consolidated=consolidated) for d in documents
            ]
        return list(self._filings[consolidated])

    def annual_accounts(
        self,
        count: int | None = None,
        *,
        start: int | None = None,
        end: int | None = None,
        consolidated: bool = False,
    ) -> list[UKFiling]:
        """Accounts, one per fiscal year (the latest filed wins, e.g. amended accounts), newest first.

        Example:
            >>> [f.fiscal_year for f in UKCompany("00445790").annual_accounts(2)]  # doctest: +SKIP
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
            start: First fiscal year (inclusive).
            end: Last fiscal year (inclusive).
            consolidated: The group's consolidated figures, from the group accounts a parent
                company files, instead of the company's own. Years without group accounts are
                empty and reported by ``check()``.

        Raises:
            NoFilingsFound: No accounts filed for the request.

        Example:
            >>> UKCompany("01074356").financials(consolidated=True).income_statement()  # doctest: +SKIP
        """
        if years is None and start is None:
            years = 3
        filings = self.annual_accounts(years, start=start, end=end, consolidated=consolidated)
        if not filings:
            raise self._none_found(_describe_span(years, start, end))
        expected = None
        if start is not None:
            expected = range(start, (end if end is not None else max(f.fiscal_year for f in filings)) + 1)
        return self._financials(filings, expected, consolidated)

    def facts(
        self, metric: str, *, start: int | None = None, end: int | None = None, consolidated: bool = False
    ) -> pd.DataFrame:
        """Long history of one line item across every accounts filing.

        Example:
            >>> UKCompany("00445790").facts("total_equity")["value"]  # doctest: +SKIP
        """
        _check_history_args(metric, start, end)
        filings = self.annual_accounts(start=start, end=end, consolidated=consolidated)
        if not filings:
            raise self._none_found(_describe_span(None, start, end))
        expected = _history_years([f.fiscal_year for f in filings], start, end)
        return self._financials(filings, expected, consolidated).history(metric)

    def _financials(
        self, filings: list[UKFiling], expected: Sequence[int] | None, consolidated: bool = False
    ) -> Financials:
        notes = []
        for f in sorted(filings, key=lambda f: f.fiscal_year):
            if f.pdf_only:
                notes.append(Issue(f.fiscal_year, "PDF only", "accounts filed as PDF: no figures to read"))
                continue
            if consolidated and not f.facts():
                notes.append(
                    Issue(
                        f.fiscal_year,
                        "no group accounts",
                        "these accounts are not group accounts: no consolidated figures (the "
                        "company's own figures are read without consolidated=True)",
                    )
                )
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
            accounts="consolidated" if consolidated else "statutory",
            basis=GROUP_BASIS_LABEL if consolidated else BASIS_LABEL,
        )

    def _none_found(self, span: str) -> NoFilingsFound:
        return NoFilingsFound(f"Companies House has no accounts filed by company {self.number}{span}.")

    def __repr__(self) -> str:
        return f"UKCompany(number={self.number!r})"
