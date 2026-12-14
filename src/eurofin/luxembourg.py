"""Luxembourg companies, from the annual accounts open data of STATEC's Central Balance Sheet Office.

Looked up by RCS number (Luxembourg Trade and Companies Register), always with an explicit
country: ``LuxembourgCompany("B10807")``, ``open_company("LU:B10807")`` or, on the command line,
``eurofin show LU:B10807``. No account or key is needed; the yearly files of filings are
downloaded once (about 250 MB each, kept as about 20 MB).

Each filing holds the year's figures and the previous year's, as filed. A fiscal year whose own
accounts are not in the files read (filed late, or older than the files read) is shown from the
previous-year column of the next accounts, and ``check()`` says so: STATEC publishes only the
lines filled in for the later year, so lines empty that year are missing from that column.
"""

from __future__ import annotations

import logging
import math
from collections.abc import Sequence
from datetime import date, timedelta
from typing import Any

import pandas as pd

from eurofin.checks import Issue
from eurofin.company import Financials, _check_history_args, _describe_span, _history_years
from eurofin.concepts import FrenchLineItem, StatementKind, luxembourg_items_for
from eurofin.exceptions import NoFilingsFound
from eurofin.sources.statec import (
    BALANCE_TYPES,
    FIRST_YEAR,
    PL_TYPES,
    PORTAL,
    Declaration,
    StatecClient,
    normalise_rcs,
)
from eurofin.statements import _DETAIL_COLUMNS, Statement

logger = logging.getLogger(__name__)

COMPANY_BASIS = "statutory accounts of the company itself (Luxembourg GAAP, STATEC Centrale des bilans)"
_TOLERANCE = 1.0  # amounts are filed to the cent; totals are validated by eCDF

_PL_FULL = (
    "7_Chida_2010",
    "7_VarStockProdFinEnCour_2010",
    "7_ProdImmo_2010",
    "7_AutExpl_2020",
    "6_MatPremAutExt_2016",
)
_PL_SHARED = (
    "6_Perso_2010",
    "8_CorrVal_2016",
    "6_AutExpl_2020",
    "7_ProdPart_2016",
    "7_ProdValMobAutTitCreaAI_2016",
    "7_AutIntProdFin_2016",
    "8_QuotePartResult_2016",
    "8_CorrValIFValMobAC_2016",
    "6_IntCharFin_2016",
    "6_ImpResult_2010",
)
# (label, total, parts): total = sum(parts) as filed.
_SUMS = (
    ("total assets = total capital, reserves and liabilities", "0_Actif_2010", ("0_Passif_2010",)),
    (
        "total assets = sum of the asset headings",
        "0_Actif_2010",
        ("1_CapNonVers_2010", "2_FraisEtab_2010", "2_AI_2010", "2_AC_2010", "4_ReguActif_2010"),
    ),
    (
        "total liabilities = equity + provisions + creditors + deferred income",
        "0_Passif_2010",
        ("1_CapProp_2010", "1_Provis_2010", "1_Dett_2016", "4_ReguPassif_2010"),
    ),
    ("profit after tax = sum of the profit and loss lines", "8_ResultAprImp_2016", _PL_FULL + _PL_SHARED),
    (
        "profit after tax = sum of the profit and loss lines",
        "8_ResultAprImp_2016",
        ("8_ResultBrut_2016",) + _PL_SHARED,
    ),
    (
        "profit for the year = profit after tax + other taxes",
        "8_ResultEx_2020",
        ("8_ResultAprImp_2016", "6_AutImp_2010"),
    ),
)


def _fiscal_year(end: date) -> int:
    return end.year - 1 if end.month <= 2 else end.year


class LuxembourgFiling:
    """One fiscal year's accounts: a balance sheet and, unless kept confidential, an income statement."""

    def __init__(
        self,
        rcs: str,
        period_start: date | None,
        period_end: date,
        currency: str,
        values: dict[str, float],
        docs: list[int],
        *,
        forms: dict[str, str],
        has_pl: bool,
        comparative_of: int | None = None,
        balance_result: float | None = None,
    ) -> None:
        self.rcs = rcs
        self.period_start = period_start
        self.period_end = period_end
        self.currency = currency
        self.values = values
        self.docs = docs
        self.forms = forms
        self.has_pl = has_pl
        self.comparative_of = comparative_of  # fiscal year whose accounts gave these figures
        self.balance_result = balance_result

    @property
    def id(self) -> str:
        """STATEC's ID_Doc of the forms (``3896965+3896967``), marked when figures are comparatives."""
        ids = "+".join(str(d) for d in self.docs)
        return f"{ids} (previous year)" if self.comparative_of is not None else ids

    @property
    def fiscal_year(self) -> int:
        return _fiscal_year(self.period_end)

    def __repr__(self) -> str:
        return f"LuxembourgFiling({self.rcs}, {self.fiscal_year}, {self.id})"


def _latest(declarations: list[Declaration], types: tuple[str, ...]) -> Declaration | None:
    found = [d for d in declarations if d.type in types]
    return max(found, key=lambda d: (d.deposited, d.doc)) if found else None


def build_filings(rcs: str, declarations: list[Declaration]) -> list[LuxembourgFiling]:
    """One filing per fiscal year, newest first: the latest forms of each period, then comparatives.

    Example:
        >>> build_filings("B1", [])
        []
    """
    by_period: dict[tuple[date, date], list[Declaration]] = {}
    for declaration in declarations:
        by_period.setdefault((declaration.start, declaration.end), []).append(declaration)
    own: dict[int, LuxembourgFiling] = {}
    sources: dict[int, tuple[Declaration | None, Declaration | None]] = {}
    for (start, end), group in sorted(by_period.items(), key=lambda kv: kv[0][1]):
        balance, pl = _latest(group, BALANCE_TYPES), _latest(group, PL_TYPES)
        forms = [d for d in (balance, pl) if d is not None]
        values = {**(balance.data if balance else {}), **(pl.data if pl else {})}
        year = _fiscal_year(end)
        own[year] = LuxembourgFiling(
            rcs,
            start,
            end,
            forms[0].currency,
            values,
            [d.doc for d in forms],
            forms={d.type: d.deposited for d in forms},
            has_pl=pl is not None,
            balance_result=balance.data.get("8_ResultEx_2020") if balance else None,
        )
        sources[year] = (balance, pl)
    filings = dict(own)
    for year, (balance, pl) in sources.items():
        own_start = own[year].period_start
        previous_end = own_start - timedelta(days=1) if own_start is not None else None
        if previous_end is None or _fiscal_year(previous_end) in filings:
            continue
        values = {**(balance.previous if balance else {}), **(pl.previous if pl else {})}
        if not values:
            continue
        forms = [d for d in (balance, pl) if d is not None]
        filings[_fiscal_year(previous_end)] = LuxembourgFiling(
            rcs,
            None,
            previous_end,
            own[year].currency,
            values,
            [d.doc for d in forms],
            forms={d.type: d.deposited for d in forms},
            has_pl=bool(pl and pl.previous),
            comparative_of=year,
            balance_result=balance.previous.get("8_ResultEx_2020") if balance else None,
        )
    return [filings[y] for y in sorted(filings, reverse=True)]


def _value(item: FrenchLineItem, filing: LuxembourgFiling) -> dict[str, Any] | None:
    line = item.layouts["lu"][0].code
    if line not in filing.values:
        return None
    raw = filing.values[line]
    return {
        "item": item.name,
        "fiscal_year": filing.fiscal_year,
        "value": raw * item.sign + 0.0,
        "concept": f"lu:{line}",
        "xbrl_value": raw,
        "sign": item.sign,
        "unit": f"iso4217:{filing.currency}",
        "decimals": 2,
        "period_start": None if item.instant else filing.period_start,
        "period_end": filing.period_end,
        "filing_id": filing.id,
    }


def build_luxembourg_statement(
    kind: StatementKind, company: str, filings: Sequence[Any], *, include_empty: bool = False
) -> Statement:
    """Build a statement from Luxembourg annual accounts (one column per fiscal year).

    Amounts are in the accounts' currency, to the cent, as filed: charges are negative.
    ``details`` keeps STATEC's line identifier of every figure (``lu:8_ResultEx_2020``).

    Example:
        >>> filings = LuxembourgCompany("B10807").annual_accounts(2)  # doctest: +SKIP
        >>> build_luxembourg_statement("income", "RTL Group S.A.", filings)  # doctest: +SKIP
    """
    ordered: list[LuxembourgFiling] = sorted(filings, key=lambda f: f.fiscal_year)
    items = luxembourg_items_for(kind)
    records = [rec for item in items for f in ordered if (rec := _value(item, f)) is not None]
    table = pd.DataFrame(index=[i.name for i in items], columns=[f.fiscal_year for f in ordered], dtype=float)
    for rec in records:
        table.loc[rec["item"], rec["fiscal_year"]] = rec["value"]
    if not include_empty:
        table = table.dropna(how="all")
    table.index.name, table.columns.name = "item", "fiscal_year"
    return Statement(kind, company, table, pd.DataFrame(records, columns=_DETAIL_COLUMNS))


class LuxembourgCompany:
    """A Luxembourg company, by RCS number: its annual accounts (STATEC open data).

    Example:
        >>> rtl = LuxembourgCompany("B10807")  # doctest: +SKIP
        >>> rtl.financials().income_statement()  # doctest: +SKIP
    """

    def __init__(self, rcs: str, *, client: StatecClient | None = None) -> None:
        self.rcs = normalise_rcs(rcs)
        self._client = client or StatecClient()
        self._name: str | None = None

    @property
    def name(self) -> str:
        """Name in the latest year of filing (the RCS number if the company filed none)."""
        if self._name is None:
            latest = self._client.latest_year()
            self._name = self._client.name(self.rcs, [latest, latest - 1]) or f"RCS {self.rcs}"
        return self._name

    @property
    def source_url(self) -> str:
        """Where the figures come from."""
        return PORTAL + "/fr/organizations/centrale-des-bilans/"

    def _file_years(self, count: int | None, start: int | None, end: int | None) -> list[int]:
        """Years of filing to read: fiscal year F is filed in F+1 (comparatives cover one more year).

        The year just before the minimum is read too when it is already cached, so that a year's
        own accounts replace the previous-year column of the next ones at no download cost.
        """
        latest = self._client.latest_year()
        last = latest if end is None else min(latest, end + 1)
        first = max(FIRST_YEAR, start + 1 if start is not None else last - max(1, (count or 3) - 1) + 1)
        cached = [y for y in self._client.cached_years() if y == first - 1]
        return cached + list(range(first, last + 1))

    def annual_accounts(
        self, count: int | None = None, *, start: int | None = None, end: int | None = None
    ) -> list[LuxembourgFiling]:
        """Accounts, one per fiscal year, newest first.

        Only the files of filing needed are read: by default the latest two, which give the
        last two fiscal years and, from their previous-year columns, the one before.

        Example:
            >>> [f.fiscal_year for f in LuxembourgCompany("B10807").annual_accounts(3)]  # doctest: +SKIP
            [2025, 2024, 2023]
        """
        years = self._file_years(count, start, end)
        filings = build_filings(self.rcs, self._client.declarations(self.rcs, years))
        found = [
            f
            for f in filings
            if (start is None or f.fiscal_year >= start) and (end is None or f.fiscal_year <= end)
        ]
        return found[:count] if count is not None else found

    def financials(
        self,
        years: int | None = None,
        *,
        start: int | None = None,
        end: int | None = None,
        consolidated: bool = False,
    ) -> Financials:
        """Statements of the most recent fiscal years (3 by default), or of a range.

        Raises:
            NoFilingsFound: No accounts in the open data for the request, or ``consolidated``
                (group accounts are not part of it).
        """
        if consolidated:
            raise NoFilingsFound(
                "STATEC's open data holds the accounts companies file through eCDF, not group accounts: no "
                f"consolidated figures for {self.rcs}. Its own accounts are read without consolidated=True."
            )
        if years is None and start is None:
            years = 3
        filings = self.annual_accounts(years, start=start, end=end)
        if not filings:
            raise self._none_found(_describe_span(years, start, end))
        expected = None
        if start is not None:
            expected = range(start, (end if end is not None else max(f.fiscal_year for f in filings)) + 1)
        return self._financials(filings, expected)

    def facts(
        self, metric: str, *, start: int | None = None, end: int | None = None, consolidated: bool = False
    ) -> pd.DataFrame:
        """History of one line item: the last three fiscal years, or those from ``start``.

        Each year of history before the last three needs one more yearly file (about 250 MB, once).

        Example:
            >>> LuxembourgCompany("B10807").facts("net_income")["value"]  # doctest: +SKIP
        """
        _check_history_args(metric, start, end)
        if consolidated:
            return self.financials(consolidated=True).history(metric)  # raises with the reason
        filings = self.annual_accounts(None if start is not None else 3, start=start, end=end)
        if not filings:
            raise self._none_found(_describe_span(None, start, end))
        expected = _history_years([f.fiscal_year for f in filings], start, end)
        return self._financials(filings, expected).history(metric)

    def _financials(self, filings: list[LuxembourgFiling], expected: Sequence[int] | None) -> Financials:
        return Financials(
            self.name,
            filings,
            expected,
            builder=build_luxembourg_statement,
            notes=[issue for f in sorted(filings, key=lambda f: f.fiscal_year) for issue in _issues(f)],
            accounts="statutory",
            basis=COMPANY_BASIS,
        )

    def _none_found(self, span: str) -> NoFilingsFound:
        return NoFilingsFound(
            f"STATEC's open data has no annual accounts for {self.rcs}{span}: companies that file late, "
            "file outside eCDF (most listed groups' parent companies use IFRS) or are not companies (sole "
            "traders) are not in it."
        )

    def __repr__(self) -> str:
        return f"LuxembourgCompany(rcs={self.rcs!r})"


def _issues(filing: LuxembourgFiling) -> list[Issue]:
    """Notes on one fiscal year: comparatives used, confidential profit and loss, broken totals."""
    values, year = filing.values, filing.fiscal_year
    issues = []
    later = filing.comparative_of
    if later is not None:
        issues.append(
            Issue(
                year,
                "comparatives",
                f"figures of the previous-year column of the {later} accounts, where lines left empty "
                f"in {later} are missing (the {year} accounts themselves were not read: pass "
                f"start={year}, unless they were filed late)",
            )
        )
    if not filing.has_pl and filing.comparative_of is None:
        issues.append(
            Issue(
                year,
                "income statement",
                "no profit and loss account published (kept confidential): only the profit for the "
                "year, from the balance sheet",
            )
        )
    if filing.comparative_of is not None:
        return issues  # partial columns: their totals cannot be checked
    checked: set[str] = set()
    for label, total, parts in _SUMS:
        if total not in values or not any(p in values for p in parts) or label in checked:
            continue
        gap = values[total] - math.fsum(values.get(p, 0.0) for p in parts)
        if abs(gap) <= _TOLERANCE:
            checked.add(label)
    for label, total, parts in _SUMS:
        if total in values and any(p in values for p in parts) and label not in checked:
            gap = values[total] - math.fsum(values.get(p, 0.0) for p in parts)
            issues.append(Issue(year, "identity", f"{label}: off by {gap:,.2f}"))
            checked.add(label)
    pl_result = values.get("8_ResultEx_2020")
    if filing.has_pl and filing.balance_result is not None and pl_result is not None:
        gap = filing.balance_result - pl_result
        if abs(gap) > _TOLERANCE:
            issues.append(
                Issue(
                    year,
                    "identity",
                    f"profit for the year in the balance sheet and the income statement differ by {gap:,.2f}",
                )
            )
    return issues
