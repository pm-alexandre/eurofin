"""Client for the Danish Business Authority's filed reports (Erhvervsstyrelsen, virk.dk).

Every Danish company files its annual report with the Danish Business Authority, and the
reports filed digitally (since about 2013) include an XBRL instance. The search service
``distribution.virk.dk/offentliggoerelser`` lists them by CVR number; no account or key is
needed. The services only answer over plain HTTP.

Most companies report under the Danish Financial Statements Act ("Danish GAAP"), tagged
with the ``fsa`` taxonomy; those are the facts read here. Large unlisted groups reporting
under IFRS file an XBRL instance without their statements, and listed companies are better
read from their ESEF report.
"""

from __future__ import annotations

import gzip
import logging
import re
import time
from dataclasses import dataclass
from datetime import date
from typing import Any
from xml.etree.ElementTree import Element

import httpx
from defusedxml import ElementTree

from eurofin import __version__
from eurofin.cache import DiskCache
from eurofin.exceptions import CompanyNotFound, EurofinError
from eurofin.filing import Fact

logger = logging.getLogger(__name__)

SEARCH_URL = "http://distribution.virk.dk/offentliggoerelser/_search"
USER_AGENT = f"eurofin/{__version__} (+https://github.com/pm-alexandre/eurofin)"
_X = "{http://www.xbrl.org/2003/instance}"
_DI = "{http://xbrl.org/2006/xbrldi}"
# Namespace -> prefix used in concept names, whatever prefix the filer chose. Other
# namespaces (company extensions) keep the filer's prefix.
NAMESPACES = {
    "http://xbrl.dcca.dk/fsa": "fsa",
    "http://xbrl.dcca.dk/gsd": "gsd",
    "http://xbrl.dcca.dk/cmn": "cmn",
    "http://xbrl.dcca.dk/arr": "arr",
    "http://xbrl.dcca.dk/mrv": "mrv",
    "http://xbrl.dcca.dk/sob": "sob",
}
_IFRS = re.compile(r"^https?://xbrl\.ifrs\.org/taxonomy/[\d-]+/ifrs-full$")
_XMLNS = re.compile(rb'xmlns:([\w.-]+)\s*=\s*"([^"]+)"')
# The group's figures in a Danish GAAP report (the parent's own are non-dimensional).
CONSOLIDATED = {"cmn:ConsolidatedSoloDimension": "cmn:ConsolidatedMember"}
_CVR = re.compile(r"^\d{8}$")
_MIN_INTERVAL = 0.5  # seconds between requests


def normalise_cvr(value: str) -> str:
    """Return an 8-digit CVR number, or raise ``ValueError``.

    Example:
        >>> normalise_cvr("38 63 52 12"), normalise_cvr("DK38635212")
        ('38635212', '38635212')
    """
    digits = re.sub(r"[\s.\-]", "", value).upper().removeprefix("DK")
    if not _CVR.match(digits):
        raise ValueError(f"{value!r} is not a Danish CVR number (8 digits)")
    if sum(int(d) * w for d, w in zip(digits, (2, 7, 6, 5, 4, 3, 2, 1), strict=True)) % 11:
        raise ValueError(f"{value!r} is not a valid Danish CVR number (check digit): check for a typo")
    return digits


@dataclass(frozen=True)
class DanishReport:
    """One annual report filed with the Danish Business Authority."""

    cvr: str
    period_start: date
    period_end: date
    xml_url: str
    published: str  # ISO timestamp of publication
    pdf_url: str | None = None
    esef_url: str | None = None  # IFRS (ESEF) instance: consolidated IFRS statements
    html_url: str | None = None  # the report as published (iXBRL), recent years

    @property
    def key(self) -> str:
        """Cache key, unique per filed report."""
        return f"dk2-{self.cvr}-{self.period_end:%Y%m%d}-{re.sub(r'[^0-9]', '', self.published)[:8]}"


class VirkClient:
    """Lists and reads the annual reports of Danish companies (no account needed).

    Example:
        >>> client = VirkClient()  # doctest: +SKIP
        >>> [r.period_end for r in client.list_reports("38635212")][-1]  # doctest: +SKIP
        datetime.date(2026, 3, 31)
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
            resp.raise_for_status()
        except httpx.HTTPError as exc:
            raise EurofinError(f"The Danish Business Authority (virk.dk) is unreachable: {exc}") from exc
        return resp

    def list_reports(self, cvr: str) -> list[DanishReport]:
        """Annual reports with an XBRL instance, oldest first (the latest filing per closing date).

        Raises:
            CompanyNotFound: No report at all for this CVR number.
        """
        cvr = normalise_cvr(cvr)
        hits = self._get(SEARCH_URL, q=f"cvrNummer:{cvr}", size=500).json()["hits"]["hits"]
        if not hits:
            raise CompanyNotFound(
                cvr,
                source="the Danish Business Authority (virk.dk)",
                identifier="CVR number",
                hint="Check the CVR number on https://datacvr.virk.dk.",
            )
        latest: dict[date, DanishReport] = {}
        for hit in hits:
            report = _report(cvr, hit["_source"])
            if report is not None and (
                report.period_end not in latest or report.published > latest[report.period_end].published
            ):
                latest[report.period_end] = report
        return [latest[d] for d in sorted(latest)]

    def load_report(self, report: DanishReport, *, esef: bool = False) -> dict[str, Any]:
        """Company name and numeric facts of one report (downloaded once, then cached).

        Args:
            report: The report.
            esef: Read its IFRS (ESEF) instance instead of the Danish GAAP one.

        Returns:
            ``{"name": str | None, "facts": [ {concept, value, unit, decimals, period_start,
            period_end, dimensions}, ... ]}``; no facts when ``esef`` and the report has none.
        """
        url = report.esef_url if esef else report.xml_url
        if url is None:
            return {"name": None, "facts": []}
        key = f"{report.key}-esef" if esef else report.key
        cached = self.cache.get(key)
        if cached is not None:
            return cached
        raw = self._get(url).content
        if raw[:2] == b"\x1f\x8b":  # served gzipped without Content-Encoding
            raw = gzip.decompress(raw)
        name, facts = parse_instance(raw)
        document = {"name": name, "facts": [_dump(f) for f in facts]}
        self.cache.set(key, document)
        return document


def _document(documents: list[dict[str, Any]], kind: str, mime: str) -> str | None:
    return next(
        (
            str(d["dokumentUrl"])
            for d in documents
            if d.get("dokumentType") == kind and d.get("dokumentMimeType") == mime and d.get("dokumentUrl")
        ),
        None,
    )


def _report(cvr: str, source: dict[str, Any]) -> DanishReport | None:
    documents = source.get("dokumenter") or []
    xml = _document(documents, "AARSRAPPORT", "application/xml")
    period = (source.get("regnskab") or {}).get("regnskabsperiode") or {}
    if xml is None or not period.get("startDato") or not period.get("slutDato"):
        return None
    return DanishReport(
        cvr=cvr,
        period_start=date.fromisoformat(period["startDato"][:10]),
        period_end=date.fromisoformat(period["slutDato"][:10]),
        xml_url=xml,
        published=str(source.get("offentliggoerelsesTidspunkt") or ""),
        pdf_url=_document(documents, "AARSRAPPORT", "application/pdf"),
        esef_url=_document(documents, "AARSRAPPORT_ESEF", "application/xml"),
        html_url=_document(documents, "AARSRAPPORT", "application/xhtml+xml"),
    )


def parse_instance(data: bytes) -> tuple[str | None, list[Fact]]:
    """Read the company name and the numeric facts of a Danish XBRL instance.

    Concepts are named with standard prefixes whatever the filer chose (``fsa:``,
    ``ifrs-full:``, ``cmn:``...); company extensions keep their own prefix. Dimensions are
    kept, with standard prefixes too: in a Danish GAAP report the parent company's own
    accounts are the non-dimensional facts and the group's are tagged :data:`CONSOLIDATED`.
    """
    prefixes = {}  # filer's prefix -> standard prefix
    namespaces = {}  # namespace -> standard prefix
    for raw_prefix, raw_uri in _XMLNS.findall(data):
        prefix, uri = raw_prefix.decode(), raw_uri.decode()
        standard = NAMESPACES.get(uri) or ("ifrs-full" if _IFRS.match(uri) else prefix)
        prefixes[prefix] = standard
        namespaces[uri] = standard
    root: Element = ElementTree.fromstring(data)
    contexts = {c.get("id"): _context(c, prefixes) for c in root.iter(f"{_X}context")}
    units = {u.get("id"): _unit(u) for u in root.iter(f"{_X}unit")}
    name = None
    facts = []
    for element in root:
        tag = element.tag if isinstance(element.tag, str) else ""
        namespace, _, local = tag[1:].partition("}")
        prefix = namespaces.get(namespace)
        if prefix == "gsd" and local == "NameOfReportingEntity" and element.text and name is None:
            name = " ".join(element.text.split())
        if prefix is None or element.get("unitRef") is None or element.get("contextRef") not in contexts:
            continue
        start, end, dimensions = contexts[element.get("contextRef")]
        try:
            value = float((element.text or "").strip())
        except ValueError:
            continue
        decimals = element.get("decimals")
        facts.append(
            Fact(
                concept=f"{prefix}:{local}",
                value=value,
                unit=units.get(element.get("unitRef")),
                decimals=int(decimals) if decimals and decimals.lstrip("-").isdigit() else None,
                period_start=start,
                period_end=end,
                dimensions=dimensions,
            )
        )
    return name, facts


def _qname(value: str, prefixes: dict[str, str]) -> str:
    prefix, sep, local = value.strip().partition(":")
    return f"{prefixes.get(prefix, prefix)}:{local}" if sep else value.strip()


def _context(element: Element, prefixes: dict[str, str]) -> tuple[date | None, date, dict[str, str]]:
    period = element.find(f"{_X}period")
    assert period is not None
    instant = period.findtext(f"{_X}instant")
    start = period.findtext(f"{_X}startDate")
    end = instant or period.findtext(f"{_X}endDate") or ""
    dimensions = {
        _qname(m.get("dimension", ""), prefixes): _qname(m.text or "", prefixes)
        for m in element.iter(f"{_DI}explicitMember")
    }
    dimensions.update(
        {_qname(m.get("dimension", ""), prefixes): "typed" for m in element.iter(f"{_DI}typedMember")}
    )
    return (
        (None if instant else date.fromisoformat(start.strip()[:10]) if start else None),
        date.fromisoformat(end.strip()[:10]),
        dimensions,
    )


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
    """Rebuild a :class:`Fact` from :meth:`VirkClient.load_report` output."""
    return Fact(
        concept=raw["concept"],
        value=raw["value"],
        unit=raw["unit"],
        decimals=raw["decimals"],
        period_start=date.fromisoformat(raw["period_start"]) if raw["period_start"] else None,
        period_end=date.fromisoformat(raw["period_end"]),
        dimensions=raw["dimensions"] or {},
    )
