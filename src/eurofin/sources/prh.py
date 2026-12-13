"""Client for the Finnish Patent and Registration Office's open data (PRH, avoindata.prh.fi).

Finnish companies may file their financial statements digitally (iXBRL); since 2021 the
Trade Register publishes the XBRL data of those statements as open data (CC BY 4.0), with no
account or key. Statements filed on paper or as PDF are not covered: in practice the service
holds the accounts of about ten thousand small and medium-sized companies a year, not those
of large groups.

Each line of a Finnish statement is tagged as a *metric* plus an *accounting code* from the
SBR taxonomy (``fi_met:md103`` "amount for the financial year" with ``fi_MC:x673``
"Liikevaihto", turnover). The code alone says what the line is, so eurofin names a fact by
its code: ``fi_MC:x673``. The same name search service (YTJ) finds Business IDs by name.
"""

from __future__ import annotations

import logging
import re
import time
from dataclasses import dataclass
from datetime import date
from typing import Any, Literal
from xml.etree.ElementTree import Element

import httpx
from defusedxml import ElementTree

from eurofin import __version__
from eurofin.cache import DiskCache
from eurofin.exceptions import CompanyNotFound, EurofinError
from eurofin.filing import Fact

logger = logging.getLogger(__name__)

XBRL_API = "https://avoindata.prh.fi/opendata-xbrl-api/v3"
YTJ_API = "https://avoindata.prh.fi/opendata-ytj-api/v3"
USER_AGENT = f"eurofin/{__version__} (+https://github.com/pm-alexandre/eurofin)"
_X = "{http://www.xbrl.org/2003/instance}"
_DI = "{http://xbrl.org/2006/xbrldi}"
_MET = "{http://www.suomi.fi/xbrl/crr/dict/met}"
_XMLNS = re.compile(rb'xmlns:([\w.-]+)\s*=\s*"([^"]+)"')
# Metrics of the main statements: the amount for the financial year (income statement) and
# the book value at closing (balance sheet). Both are dated at the closing date.
FLOW_METRIC = "md103"
STOCK_METRIC = "mi53"
_NAME, _START, _END = "si168", "di120", "di121"  # company name, first and last day of the year
_BUSINESS_ID = re.compile(r"^(\d{7})-?(\d)$")
_MIN_INTERVAL = 0.5  # seconds between requests


def normalise_business_id(value: str) -> str:
    """Return a Finnish Business ID (Y-tunnus) written ``NNNNNNN-N``, or raise ``ValueError``.

    Example:
        >>> normalise_business_id("0681365-1"), normalise_business_id("FI06813651")
        ('0681365-1', '0681365-1')
    """
    compact = re.sub(r"[\s.]", "", value).upper().removeprefix("FI")
    match = _BUSINESS_ID.match(compact)
    if not match:
        raise ValueError(f"{value!r} is not a Finnish Business ID (7 digits, hyphen, check digit: 0112038-9)")
    digits, check = match.groups()
    remainder = sum(int(d) * w for d, w in zip(digits, (7, 9, 10, 5, 8, 4, 2), strict=True)) % 11
    if remainder == 1 or (0 if remainder == 0 else 11 - remainder) != int(check):
        raise ValueError(f"{value!r} is not a valid Finnish Business ID (check digit): check for a typo")
    return f"{digits}-{check}"


@dataclass(frozen=True)
class FinnishReport:
    """One digitally filed financial statement in the Finnish Trade Register."""

    business_id: str
    period_end: date
    registered: date | None = None

    @property
    def key(self) -> str:
        """Cache key, unique per statement."""
        return f"fi2-{self.business_id}-{self.period_end:%Y%m%d}"

    @property
    def url(self) -> str:
        """The statement's XBRL data on the open data service."""
        return (
            f"{XBRL_API}/financial?businessId={self.business_id}&financialDate={self.period_end.isoformat()}"
        )


class PrhClient:
    """Lists and reads the digitally filed statements of Finnish companies (no account needed).

    Example:
        >>> client = PrhClient()  # doctest: +SKIP
        >>> [r.period_end for r in client.list_reports("0681365-1")][-1]  # doctest: +SKIP
        datetime.date(2025, 12, 31)
    """

    def __init__(self, cache: DiskCache | None = None, http: httpx.Client | None = None) -> None:
        self.cache = cache or DiskCache()
        self._http = http or httpx.Client(
            timeout=120, headers={"User-Agent": USER_AGENT}, follow_redirects=True
        )
        self._last_call = 0.0

    def _get(self, url: str, **params: Any) -> httpx.Response:
        wait = _MIN_INTERVAL - (time.monotonic() - self._last_call)
        if wait > 0:
            time.sleep(wait)
        self._last_call = time.monotonic()
        try:
            resp = self._http.get(url, params=params or None)
            if resp.status_code == 429:
                raise EurofinError(
                    "The Finnish open data service (avoindata.prh.fi) asks to slow down: "
                    "try again in a minute."
                )
            resp.raise_for_status()
        except httpx.HTTPError as exc:
            raise EurofinError(
                f"The Finnish open data service (avoindata.prh.fi) is unreachable: {exc}"
            ) from exc
        return resp

    def list_reports(self, business_id: str) -> list[FinnishReport]:
        """Digitally filed statements, oldest first.

        Raises:
            CompanyNotFound: No digitally filed statement for this Business ID.
        """
        business_id = normalise_business_id(business_id)
        found: list[dict[str, Any]] = []
        page = 1
        while True:
            data = self._get(f"{XBRL_API}/financials", businessId=business_id, page=page).json()
            found += data.get("financials") or []
            if not data.get("financials") or len(found) >= int(data.get("totalResults") or 0):
                break
            page += 1
        if not found:
            raise CompanyNotFound(
                business_id,
                source="the Finnish Trade Register's open data (avoindata.prh.fi)",
                identifier="Business ID",
                hint=(
                    "Only statements filed digitally (iXBRL, since 2021) are published as data; "
                    "check the Business ID on https://www.ytj.fi."
                ),
            )
        reports = {
            date.fromisoformat(f["financialDate"]): FinnishReport(
                business_id,
                date.fromisoformat(f["financialDate"]),
                date.fromisoformat(f["registrationDate"]) if f.get("registrationDate") else None,
            )
            for f in found
        }
        return [reports[d] for d in sorted(reports)]

    def load_report(self, report: FinnishReport) -> dict[str, Any]:
        """Company name and numeric facts of one statement (downloaded once, then cached).

        Returns:
            ``{"name": str | None, "costs": "negative" | "positive" | None, "facts": [ {concept,
            value, unit, decimals, period_start, period_end, dimensions}, ... ]}``; ``costs`` is
            the sign convention of the statement's expenses, see :func:`cost_convention`.
        """
        cached = self.cache.get(report.key)
        if cached is not None:
            return cached
        raw = self._get(
            f"{XBRL_API}/financial",
            businessId=report.business_id,
            financialDate=report.period_end.isoformat(),
        ).content
        name, facts = parse_instance(raw)
        document = {"name": name, "costs": cost_convention(facts), "facts": [_dump(f) for f in facts]}
        self.cache.set(report.key, document)
        return document

    def search(self, name: str, *, limit: int = 10) -> list[dict[str, str]]:
        """Find Finnish companies by name in the business information system (YTJ).

        Returns:
            Dicts with ``business_id``, ``name``, ``form``, ``postcode``, ``city``,
            ``industry`` and ``status`` (``"active"`` or ``"ended"``), active companies first.

        Example:
            >>> PrhClient().search("sykli")[0]["business_id"]  # doctest: +SKIP
            '0681365-1'
        """
        companies = self._get(f"{YTJ_API}/companies", name=name).json().get("companies") or []
        results = [parse_company(c) for c in companies]
        results.sort(key=lambda r: (r["status"] != "active", _name_rank(r["name"], name)))
        return results[:limit]


def parse_company(record: dict[str, Any]) -> dict[str, str]:
    """Flatten one YTJ company record (current name, English descriptions)."""
    names = record.get("names") or []
    current = [n for n in names if not n.get("endDate")]
    main = next((n for n in current if n.get("type") == "1"), current[0] if current else (names or [{}])[0])
    addresses: list[dict[str, Any]] = sorted(record.get("addresses") or [], key=lambda a: a.get("type", 9))
    address = addresses[0] if addresses else {}
    offices = address.get("postOffices") or []
    city = next((o.get("city") for o in offices if o.get("languageCode") == "1"), None) or next(
        (o.get("city") for o in offices), ""
    )
    forms = record.get("companyForms") or []
    return {
        "business_id": str((record.get("businessId") or {}).get("value", "")),
        "name": str(main.get("name", "")),
        "form": _english(forms[0].get("descriptions") if forms else None),
        "postcode": str(address.get("postCode") or ""),
        "city": str(city or "").title(),
        "industry": _english((record.get("mainBusinessLine") or {}).get("descriptions")),
        "status": "ended" if record.get("endDate") else "active",
    }


def _english(descriptions: list[dict[str, Any]] | None) -> str:
    """The English description (language code 3), else the first one."""
    items = descriptions or []
    chosen = next((d for d in items if d.get("languageCode") == "3"), items[0] if items else {})
    return str(chosen.get("description") or "")


def _name_rank(found: str, query: str) -> int:
    found, query = found.casefold(), query.casefold()
    return 0 if found == query else 1 if found.startswith(query) else 2


def parse_instance(data: bytes) -> tuple[str | None, list[Fact]]:
    """Read the company name and the numeric facts of a Finnish SBR (XBRL) instance.

    Lines of the main statements become facts named by their accounting code, with no
    dimension: ``fi_MC:x673`` (turnover) for the financial year, ``fi_MC:x360`` (total assets)
    at closing. Amounts for the year are dated at the closing date in the instance; they get
    the financial year as period here, so they read like any income statement fact. Prior-year
    comparatives (``fi_dim:REF``) and other metrics keep their dimensions, so they stay in the
    raw facts without being taken as this year's figures.
    """
    prefixes = {p.decode(): _standard_prefix(u.decode()) or p.decode() for p, u in _XMLNS.findall(data)}
    root: Element = ElementTree.fromstring(data)
    contexts = {c.get("id"): _context(c, prefixes) for c in root.iter(f"{_X}context")}
    units = {u.get("id"): _unit(u) for u in root.iter(f"{_X}unit")}
    texts: dict[str, str] = {}
    for element in root:
        local = _local(element)
        if (
            local in (_NAME, _START, _END)
            and element.text
            and not contexts.get(element.get("contextRef"), (0, {}))[1]
        ):
            texts.setdefault(local, " ".join(element.text.split()))
    start = _date(texts.get(_START))
    end = _date(texts.get(_END))
    facts = []
    for element in root:
        tag = element.tag if isinstance(element.tag, str) else ""
        if (
            not tag.startswith(_MET)
            or element.get("unitRef") is None
            or element.get("contextRef") not in contexts
        ):
            continue
        try:
            value = float((element.text or "").strip())
        except ValueError:
            continue
        instant, dimensions = contexts[element.get("contextRef")]
        metric = tag[len(_MET) :]
        code = dimensions.get("fi_dim:MCY")
        period_start = None
        if code is not None and set(dimensions) == {"fi_dim:MCY"} and metric in (FLOW_METRIC, STOCK_METRIC):
            concept, dimensions = code, {}
            if metric == FLOW_METRIC:
                if start is None or instant != end:
                    continue  # no financial year to date it with: never guess a period
                period_start = start
        else:
            concept = f"fi_met:{metric}"
        decimals = element.get("decimals")
        facts.append(
            Fact(
                concept=concept,
                value=value,
                unit=units.get(element.get("unitRef")),
                decimals=int(decimals) if decimals and decimals.lstrip("-").isdigit() else None,
                period_start=period_start,
                period_end=instant,
                dimensions=dimensions,
            )
        )
    return texts.get(_NAME), facts


def cost_convention(facts: list[Fact]) -> Literal["negative", "positive"] | None:
    """How a statement signs its expenses, read from its own subtotals.

    Finnish statements in the open data come in two conventions: expenses as negative amounts
    (their effect on profit, as in most statements registered until 2025) or as positive
    amounts of cost (most statements registered from 2026). Income taxes and the net
    financial items (:data:`~eurofin.concepts.FI_COST_CODES`) follow the same convention. The
    convention is the one under which the statement adds up: revenue and other operating
    income plus or minus the operating expenses give the operating profit; failing that, the
    operating profit plus or minus the net financial items give the profit before
    appropriations and taxes.

    Returns:
        ``"negative"``, ``"positive"``, or ``None`` when the subtotals cannot tell (then the
        expense lines are left out rather than guessed).

    Example:
        >>> cost_convention([])  # nothing to add up
    """
    values = {
        f.concept: f.value
        for f in facts
        if not f.dimensions and f.period_start and isinstance(f.value, float)
    }

    def get(code: str) -> float:
        return values.get(f"fi_MC:{code}", 0.0)

    tests = []
    expenses = sum(get(c) for c in ("x758", "x5", "x448", "x1869"))
    if "fi_MC:x689" in values and expenses:
        income = sum(get(c) for c in ("x673", "x49", "x48", "x4"))
        tests.append((income + expenses, income - expenses, get("x689")))
    if "fi_MC:x689" in values and "fi_MC:x738" in values and get("x12"):
        tests.append((get("x689") + get("x12"), get("x689") - get("x12"), get("x738")))
    for as_negative, as_positive, total in tests:
        negative, positive = abs(as_negative - total) < 2, abs(as_positive - total) < 2
        if negative != positive:
            return "negative" if negative else "positive"
    return None


def _local(element: Element) -> str:
    tag = element.tag if isinstance(element.tag, str) else ""
    return tag.rpartition("}")[2] if tag.startswith(_MET) else ""


def _date(text: str | None) -> date | None:
    try:
        return date.fromisoformat(text.strip()[:10]) if text else None
    except ValueError:
        return None


def _standard_prefix(uri: str) -> str | None:
    """``fi_MC``, ``fi_RF``, ``fi_dim``... for the SBR dictionary namespaces."""
    if uri == "http://www.suomi.fi/xbrl/crr/dict/dim":
        return "fi_dim"
    if uri.startswith("http://www.suomi.fi/xbrl/crr/dict/dom/"):
        return "fi_" + uri.rsplit("/", 1)[1]
    return None


def _qname(value: str, prefixes: dict[str, str]) -> str:
    """``fi_MC:x673`` whatever prefix the filer chose for the code list."""
    prefix, sep, local = value.strip().partition(":")
    return f"{prefixes.get(prefix, prefix)}:{local}" if sep else value.strip()


def _context(element: Element, prefixes: dict[str, str]) -> tuple[date, dict[str, str]]:
    period = element.find(f"{_X}period")
    assert period is not None
    end = period.findtext(f"{_X}instant") or period.findtext(f"{_X}endDate") or ""
    dimensions = {
        _qname(m.get("dimension", ""), prefixes): _qname(m.text or "", prefixes)
        for m in element.iter(f"{_DI}explicitMember")
    }
    dimensions.update(
        {_qname(m.get("dimension", ""), prefixes): "typed" for m in element.iter(f"{_DI}typedMember")}
    )
    return date.fromisoformat(end.strip()[:10]), dimensions


def _unit(element: Element) -> str | None:
    measures = [(m.text or "").strip() for m in element.iter(f"{_X}measure")]
    return "/".join(measures) if measures else None


def _dump(fact: Fact) -> dict[str, Any]:
    return {
        "concept": fact.concept,
        "value": fact.value,
        "unit": fact.unit,
        "decimals": fact.decimals,
        "period_start": fact.period_start.isoformat() if fact.period_start else None,
        "period_end": fact.period_end.isoformat(),
        "dimensions": fact.dimensions,
    }


def load_fact(raw: dict[str, Any]) -> Fact:
    """Rebuild a :class:`Fact` from :meth:`PrhClient.load_report` output."""
    return Fact(
        concept=raw["concept"],
        value=raw["value"],
        unit=raw["unit"],
        decimals=raw["decimals"],
        period_start=date.fromisoformat(raw["period_start"]) if raw["period_start"] else None,
        period_end=date.fromisoformat(raw["period_end"]),
        dimensions=raw["dimensions"] or {},
    )
