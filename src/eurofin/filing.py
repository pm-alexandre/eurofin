"""Filings and the XBRL facts they contain."""

from __future__ import annotations

import logging
import math
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import TYPE_CHECKING, Any

import pandas as pd
from pydantic import BaseModel, ConfigDict, PrivateAttr

from eurofin.sources.xbrl_filings import BASE_URL, XbrlFilingsClient

if TYPE_CHECKING:
    from eurofin.notes import Notes

logger = logging.getLogger(__name__)

# Dimensions every fact carries; a fact with no other dimension is a consolidated total.
_CORE_DIMENSIONS = frozenset({"concept", "entity", "period", "unit", "language"})
# An annual duration fact covers roughly one year (allows 52/53-week years and short first years).
_ANNUAL_DAYS = range(350, 380)
_PUBLICATION_LAG_DAYS = 60


def _parse_point(text: str, *, is_end: bool) -> date:
    """Parse an xBRL-JSON date or datetime.

    In xBRL-JSON, ``2025-01-01T00:00:00`` used as an end/instant means "end of 2024-12-31".
    """
    text = text.rstrip("Z")
    if "T" not in text:
        return date.fromisoformat(text)
    moment = datetime.fromisoformat(text)
    if is_end and moment.time() == datetime.min.time():
        return moment.date() - timedelta(days=1)
    return moment.date()


def parse_period(text: str) -> tuple[date | None, date]:
    """Parse an xBRL-JSON period into ``(start, end)`` inclusive dates; ``start`` is ``None`` for instants.

    Example:
        >>> parse_period("2024-01-01T00:00:00/2025-01-01T00:00:00")
        (datetime.date(2024, 1, 1), datetime.date(2024, 12, 31))
        >>> parse_period("2025-01-01T00:00:00")
        (None, datetime.date(2024, 12, 31))
    """
    if "/" in text:
        start, end = text.split("/", 1)
        return _parse_point(start, is_end=False), _parse_point(end, is_end=True)
    return None, _parse_point(text, is_end=True)


@dataclass(frozen=True, slots=True)
class Fact:
    """One XBRL fact, with everything needed to audit it.

    Values are stored exactly as reported: xBRL-JSON values are already in full units,
    ``decimals`` only says how they were rounded (``-6`` = to the million).

    Attributes:
        concept: Full concept name, e.g. ``"ifrs-full:Revenue"``.
        value: Numeric value (``float``), text, or ``None`` if nil.
        unit: Unit such as ``"iso4217:EUR"`` or ``"iso4217:EUR/xbrli:shares"``; ``None`` for text.
        decimals: Rounding precision as reported, or ``None``.
        period_start: First day of a duration, ``None`` for an instant.
        period_end: Last day of a duration, or the instant date.
        dimensions: Extra dimensions (segments, equity components...); empty for consolidated totals.

    Example:
        >>> fact.concept, fact.value, fact.unit  # doctest: +SKIP
        ('ifrs-full:ProfitLoss', 5274000000.0, 'iso4217:EUR')
    """

    concept: str
    value: float | str | None
    unit: str | None
    decimals: int | None
    period_start: date | None
    period_end: date
    dimensions: dict[str, str] = field(default_factory=dict)

    @property
    def is_instant(self) -> bool:
        """True for balance-sheet style facts measured at a point in time."""
        return self.period_start is None

    @property
    def currency(self) -> str | None:
        """ISO currency code for monetary facts (``"EUR"``), else ``None``."""
        if self.unit and self.unit.startswith("iso4217:") and "/" not in self.unit:
            return self.unit.split(":", 1)[1]
        return None

    @classmethod
    def from_xbrl_json(cls, raw: dict[str, Any]) -> Fact:
        """Build a fact from one entry of an xBRL-JSON ``facts`` object.

        Example:
            >>> Fact.from_xbrl_json({"value": "12", "decimals": -6, "dimensions": {
            ...     "concept": "ifrs-full:Revenue", "period": "2025-01-01T00:00:00/2026-01-01T00:00:00",
            ...     "unit": "iso4217:EUR"}}).value
            12.0
        """
        dims = raw["dimensions"]
        start, end = parse_period(dims["period"])
        unit = dims.get("unit")
        value: float | str | None = raw.get("value")
        if value is not None and unit is not None:
            value = float(value)
        decimals = raw.get("decimals")
        return cls(
            concept=dims["concept"],
            value=value,
            unit=unit,
            decimals=int(decimals) if isinstance(decimals, (int, str)) and decimals != "INF" else None,
            period_start=start,
            period_end=end,
            dimensions={k: v for k, v in dims.items() if k not in _CORE_DIMENSIONS},
        )


class Filing(BaseModel):
    """An annual financial report (ESEF) published on filings.xbrl.org.

    Facts are downloaded lazily (and cached on disk) the first time they are needed.

    Example:
        >>> filing = Company("Vinci").filings()[0]  # doctest: +SKIP
        >>> filing.period_end, filing.fiscal_year  # doctest: +SKIP
        (datetime.date(2025, 12, 31), 2025)
    """

    model_config = ConfigDict(frozen=True)

    id: str
    lei: str
    period_end: date
    country: str | None = None
    date_added: str | None = None
    json_url: str
    viewer_url: str | None = None
    package_url: str | None = None
    error_count: int | None = None

    _client: XbrlFilingsClient | None = PrivateAttr(default=None)
    _facts: list[Fact] | None = PrivateAttr(default=None)

    @property
    def fiscal_year(self) -> int:
        """Fiscal year label.

        The calendar year in which the period ends, except for periods ending in January or
        February, which belong to the previous year: 52/53-week years ending on 1 January
        (Ahold Delhaize) and retail years ending on 31 January (Inditex's "2024" year ends
        in January 2025). The exact closing date is always kept in :attr:`period_end`.

        Example:
            >>> Filing(id="1", lei="X", period_end=date(2025, 1, 31), json_url="/x").fiscal_year
            2024
        """
        return self.period_end.year - 1 if self.period_end.month <= 2 else self.period_end.year

    def annual_period_end(self) -> date | None:
        """Closing date of the full year this report covers, or None for an interim report.

        filings.xbrl.org also holds interim (quarterly, half-year) reports for some companies.
        A report is annual when it contains consolidated facts for a ~12-month period. That
        period normally ends on :attr:`period_end`; for a few filers (Unilever) the API gives
        the publication date instead, so a year ending up to 60 days earlier is accepted.
        Downloads the facts on first call.

        Example:
            >>> novo = Company("Novo Nordisk A/S")
            >>> [f.period_end for f in novo.filings() if f.annual_period_end()]  # doctest: +SKIP
        """
        ends = {
            f.period_end
            for f in self.facts()
            if self._is_main(f)
            and f.period_start is not None
            and 0 <= (self.period_end - f.period_end).days <= _PUBLICATION_LAG_DAYS
            and (f.period_end - f.period_start).days + 1 in _ANNUAL_DAYS
        }
        return max(ends) if ends else None

    def is_annual(self) -> bool:
        """True if the report covers a full year: see :meth:`annual_period_end`.

        Example:
            >>> Company("Vinci").filings()[0].is_annual()  # doctest: +SKIP
            True
        """
        return self.annual_period_end() is not None

    @classmethod
    def from_api(cls, lei: str, attrs: dict[str, Any], client: XbrlFilingsClient) -> Filing:
        """Build a filing from the attributes returned by :meth:`XbrlFilingsClient.list_filings`."""
        filing = cls(
            id=str(attrs["id"]),
            lei=lei,
            period_end=date.fromisoformat(attrs["period_end"]),
            country=attrs.get("country"),
            date_added=attrs.get("date_added"),
            json_url=attrs["json_url"],
            viewer_url=_absolute(attrs.get("viewer_url")),
            package_url=attrs.get("package_url"),
            error_count=attrs.get("error_count"),
        )
        filing._client = client
        return filing

    def facts(self) -> list[Fact]:
        """Return every dated fact of the report (downloaded on first call).

        Facts without a period ("forever" facts, mostly text) cannot belong to a statement
        and are skipped.

        Example:
            >>> len(filing.facts())  # doctest: +SKIP
            6153
        """
        if self._facts is None:
            client = self._client or XbrlFilingsClient()
            report = client.load_report(self.id, self.json_url)
            raw_facts = report["facts"].values()
            self._facts = [
                Fact.from_xbrl_json(raw)
                for raw in raw_facts
                if "period" in raw["dimensions"] and "concept" in raw["dimensions"]
            ]
            skipped = len(raw_facts) - len(self._facts)
            if skipped:
                logger.debug("Filing %s: skipped %d facts without period", self.id, skipped)
        return self._facts

    @property
    def package_link(self) -> str | None:
        """Absolute link to the report package (ZIP with the XHTML report), to download it.

        Example:
            >>> Company("Vinci").filings()[0].package_link  # doctest: +SKIP
            'https://filings.xbrl.org/213800WFQ334R8UXUG83/2025-12-31/ESEF/FR/0/VINCI-2025-12-31-1-fr.zip'
        """
        return _absolute(self.package_url)

    def open(self) -> str | None:
        """Open the annual report in the web browser (filings.xbrl.org's viewer); returns the link.

        Example:
            >>> Company("Vinci").filings()[0].open()  # doctest: +SKIP
        """
        import webbrowser

        link = self.viewer_url or self.package_link
        if link:
            webbrowser.open(link)
        return link

    def notes(self) -> Notes:
        """The notes and policies of the report, as text (ESEF tags them since 2022).

        Example:
            >>> notes = Company("Vinci").filings()[0].notes()  # doctest: +SKIP
            >>> print(notes["income tax"].text[:300])  # doctest: +SKIP
        """
        from eurofin.notes import notes_from_report

        return notes_from_report(self.report(), company=self._entity_name(), fiscal_year=self.fiscal_year)

    def entity_info(self) -> dict[str, str]:
        """What the report says about the company: name, legal form, registered office, activities...

        Example:
            >>> Company("Vinci").filings()[0].entity_info()["legal_form"]  # doctest: +SKIP
            'société anonyme à conseil d’administration'
        """
        from eurofin.notes import entity_info_from_report

        return entity_info_from_report(self.report())

    def _entity_name(self) -> str:
        from eurofin.notes import ENTITY_CONCEPTS, html_to_text

        concept = ENTITY_CONCEPTS["name"]
        for raw in self.report().get("facts", {}).values():
            if raw.get("dimensions", {}).get("concept") == concept and isinstance(raw.get("value"), str):
                return html_to_text(raw["value"])
        return self.lei

    def report(self) -> dict[str, Any]:
        """The raw xBRL-JSON document (cached), e.g. for its ``documentInfo``."""
        return (self._client or XbrlFilingsClient()).load_report(self.id, self.json_url)

    @property
    def client(self) -> XbrlFilingsClient:
        """The client this filing was listed with."""
        return self._client or XbrlFilingsClient()

    def _is_main(self, fact: Fact) -> bool:
        """True for the facts of the main statements: here the non-dimensional ones."""
        return not fact.dimensions

    def fact(self, concept: str, *, instant: bool) -> Fact | None:
        """Return the consolidated fact of ``concept`` for this filing's own fiscal year.

        Only non-dimensional facts whose period matches the filing's closing date are considered:
        an instant at ``period_end`` (balance sheet), or a ~12-month duration ending on it.

        Args:
            concept: Full concept name, e.g. ``"ifrs-full:Assets"``.
            instant: ``True`` for balance-sheet concepts, ``False`` for income/cash-flow ones.

        Returns:
            The fact, or ``None`` if the concept is not reported for that period.

        Example:
            >>> filing.fact("ifrs-full:ProfitLoss", instant=False).value  # doctest: +SKIP
            5275000000.0
        """
        matches = [
            f
            for f in self.facts()
            if f.concept == concept
            and self._is_main(f)
            and f.value is not None
            and f.period_end == self.period_end
            and f.is_instant == instant
            and (instant or (f.period_end - f.period_start).days + 1 in _ANNUAL_DAYS)  # type: ignore[operator]
        ]
        if not matches:
            return None
        best = max(matches, key=lambda f: f.decimals if f.decimals is not None else -99)
        for other in matches:
            if not _consistent(best, other):
                logger.warning(
                    "Filing %s reports conflicting values for %s: %s vs %s; keeping the most precise",
                    self.id,
                    concept,
                    best.value,
                    other.value,
                )
        return best

    def query(
        self,
        search: str | None = None,
        *,
        dimensional: bool | None = None,
        own_year: bool = False,
        text: bool = False,
    ) -> pd.DataFrame:
        """Every fact of the report as a table, filtered: the raw material behind the statements.

        Unlike the statements, nothing is mapped or left out: company-specific extension
        concepts, segment and other dimensional breakdowns, comparatives of earlier years.

        Args:
            search: Words that must all appear in the concept name (case-insensitive), e.g.
                ``"revenue"`` or ``"lease liabilities"``; a full concept name works too.
            dimensional: ``False`` for totals only, ``True`` for breakdowns only (segments,
                equity components...), ``None`` for both.
            own_year: Only facts of the report's own fiscal year (no comparatives).
            text: Include text facts (policies, notes); numeric facts only by default.

        Returns:
            One row per fact: ``concept``, ``value``, ``unit``, ``decimals``, ``period_start``
            (empty for an instant), ``period_end``, ``dimensions`` (``"axis=member; ..."``,
            empty for a total), sorted by concept then newest period first. A figure tagged
            twice with the same value (statement and note) gives one row.

        Example:
            >>> Company("Vinci").annual_report(2024).query("revenue", dimensional=True)  # doctest: +SKIP
        """
        words = [w for w in re.split(r"[\s_:-]+", (search or "").lower()) if w]
        rows = []
        for fact in self.facts():
            if not text and not (isinstance(fact.value, float) or fact.value is None):
                continue
            if dimensional is not None and bool(fact.dimensions) != dimensional:
                continue
            if own_year and fact.period_end != self.period_end:
                continue
            name = fact.concept.lower()
            if any(w not in name for w in words) and (search or "").lower() != name:
                continue
            rows.append(
                {
                    "concept": fact.concept,
                    "value": fact.value,
                    "unit": fact.unit,
                    "decimals": fact.decimals,
                    "period_start": fact.period_start,
                    "period_end": fact.period_end,
                    "dimensions": "; ".join(f"{k}={v}" for k, v in sorted(fact.dimensions.items())),
                }
            )
        table = pd.DataFrame(rows, columns=FACT_COLUMNS)
        if table.empty:
            return table
        # Inline XBRL often tags the same figure twice (statement and note): one row is enough.
        table = table.drop_duplicates()
        table = table.sort_values(["concept", "period_end", "dimensions"], ascending=[True, False, True])
        return table.reset_index(drop=True)


FACT_COLUMNS = ["concept", "value", "unit", "decimals", "period_start", "period_end", "dimensions"]


def _absolute(url: str | None) -> str | None:
    """Make a filings.xbrl.org relative link absolute, so it can be opened or cited."""
    if url and url.startswith("/"):
        return BASE_URL + url
    return url


def _consistent(a: Fact, b: Fact) -> bool:
    """True if two numeric facts agree within the coarser rounding of the two."""
    if not isinstance(a.value, float) or not isinstance(b.value, float):
        return a.value == b.value
    decimals = min(d for d in (a.decimals, b.decimals, 99) if d is not None)
    tolerance = 0.5 * 10 ** (-decimals) if decimals < 99 else 0.0
    return math.isclose(a.value, b.value, abs_tol=tolerance + 1e-9)
