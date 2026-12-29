"""Client for the Slovak Register of Financial Statements (Register účtovných závierok, RÚZ).

The register publishes, through an open API (``registeruz.sk/cruz-public/api``, CC0, no account
or key), the financial statements every Slovak company files. Statements prepared under Slovak
GAAP are filed as forms whose cells are published as data: template 699 ("Úč POD", the
standard statements) and template 687 ("Úč MUJ", micro entities), both in use since 2014. IFRS
statements, filed by large companies, are PDF documents only and are not read.

A form's ``data`` arrays hold the cells row by row, left to right: for each row of the template,
the current and the previous period (on the assets side of template 699: gross, adjustments,
net current and net previous period). Companies are looked up by IČO (8 digits); the register has
no name search, so names are searched in the register of legal persons (RPO) of the Statistical
Office of the Slovak Republic (CC BY 4.0, no account or key).
"""

from __future__ import annotations

import logging
import re
import time
import unicodedata
from dataclasses import dataclass
from datetime import date
from typing import Any

import httpx

from eurofin import __version__
from eurofin.cache import DiskCache
from eurofin.exceptions import CompanyNotFound, EurofinError

logger = logging.getLogger(__name__)

API = "https://www.registeruz.sk/cruz-public/api"
WEB = "https://www.registeruz.sk/cruz-public/domain/accountingentity/show"
NAMES_API = "https://api.statistics.sk/rpo/v1/search"
_TRADE_REGISTER = "Obchodný register"  # companies; sole traders are in another register
USER_AGENT = f"eurofin/{__version__} (+https://github.com/pm-alexandre/eurofin)"
_MIN_INTERVAL = 0.2  # seconds between requests: the register states no limit, stay polite
_NAMES_PAUSE = 3.0
_ICO = re.compile(r"^\d{6,8}$")

# Templates read, with, for each table (1 assets, 2 equity and liabilities, 3 income
# statement): number of the first row, number of rows, data columns per row, and the column of
# the current and of the previous period. Checked against the templates served by the API
# (``/api/sablona?id=699`` and ``?id=687``).
TEMPLATES: dict[int, dict[int, tuple[int, int, int, int, int]]] = {
    699: {1: (1, 78, 4, 2, 3), 2: (79, 67, 2, 0, 1), 3: (1, 61, 2, 0, 1)},
    687: {1: (1, 23, 2, 0, 1), 2: (24, 22, 2, 0, 1), 3: (1, 38, 2, 0, 1)},
}
TEMPLATE_NAMES = {699: "Úč POD", 687: "Úč MUJ"}
_ORDINARY = {"Riadna", "Mimoriadna", "Kombinovaná"}  # ordinary, extraordinary, combined (not interim)


def normalise_ico(value: str) -> str:
    """Return a Slovak company number (IČO) as 8 digits, or raise ``ValueError``.

    Example:
        >>> normalise_ico("31 333 532"), normalise_ico("SK31333532"), normalise_ico("686395")
        ('31333532', '31333532', '00686395')
    """
    compact = re.sub(r"[\s.\-/]", "", value).upper().removeprefix("SK")
    if not _ICO.match(compact):
        raise ValueError(f"{value!r} is not a Slovak company number (IČO: 8 digits, e.g. 31333532)")
    return compact.zfill(8)


def _fold(text: str) -> str:
    return unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().casefold()


@dataclass(frozen=True)
class SlovakStatement:
    """One set of financial statements filed with the register (not yet downloaded)."""

    id: int
    ico: str
    period_start: date
    period_end: date
    kind: str  # "Riadna" ordinary, "Mimoriadna" extraordinary...
    filed: date | None
    report_ids: tuple[int, ...]

    @property
    def fiscal_year(self) -> int:
        """Calendar year of the closing date (January and February closings: the year before)."""
        return self.period_end.year - 1 if self.period_end.month <= 2 else self.period_end.year


def _month_start(text: str) -> date:
    year, month = (int(x) for x in text.split("-")[:2])
    return date(year, month, 1)


def _month_end(text: str) -> date:
    start = _month_start(text)
    following = date(start.year + start.month // 12, start.month % 12 + 1, 1)
    return date.fromordinal(following.toordinal() - 1)


def parse_amount(raw: Any) -> float | None:
    """A cell of a form: ``"12207"``, ``"-35.5"``; an empty cell is ``None`` (not filled in).

    Example:
        >>> parse_amount("-1234.50"), parse_amount("")
        (-1234.5, None)
    """
    text = str(raw or "").strip().replace(" ", "")
    if not text:
        return None
    return float(text)


def parse_report(report: dict[str, Any]) -> dict[str, Any] | None:
    """Cells of a Slovak GAAP form as ``{"template", "currency", "values"}``, or ``None``.

    ``values`` maps ``"table:row"`` to ``[current, previous]`` (``None`` when not filled in).
    Returns ``None`` for other documents (IFRS PDFs, auditor's reports...), for data the
    register does not publish, and for forms whose cell count does not match the template.

    Example:
        >>> parse_report({"idSablony": 709, "prilohy": []}) is None
        True
    """
    template = report.get("idSablony")
    tables = (report.get("obsah") or {}).get("tabulky") or []
    if template not in TEMPLATES or not tables:
        return None
    layout = TEMPLATES[template]
    if len(tables) != len(layout):
        logger.warning("RÚZ report %s: %d tables, expected %d", report.get("id"), len(tables), len(layout))
        return None
    values: dict[str, list[float | None]] = {}
    for number, table in enumerate(tables, start=1):
        first, rows, columns, current, previous = layout[number]
        cells = table.get("data") or []
        if len(cells) != rows * columns:
            logger.warning(
                "RÚZ report %s, table %d: %d cells, expected %d",
                report.get("id"),
                number,
                len(cells),
                rows * columns,
            )
            return None
        for i in range(rows):
            row = cells[i * columns : (i + 1) * columns]
            values[f"{number}:{first + i}"] = [parse_amount(row[current]), parse_amount(row[previous])]
    return {"template": template, "currency": str(report.get("mena") or "EUR"), "values": values}


class RuzClient:
    """Lists and reads the financial statements of Slovak companies (no account needed).

    Example:
        >>> client = RuzClient()  # doctest: +SKIP
        >>> [s.fiscal_year for s in client.list_statements("31333532")][:2]  # doctest: +SKIP
    """

    def __init__(self, cache: DiskCache | None = None, http: httpx.Client | None = None) -> None:
        self.cache = cache or DiskCache()
        self._http = http or httpx.Client(timeout=60, headers={"User-Agent": USER_AGENT})
        self._last_call = 0.0

    def _get(self, path: str, **params: Any) -> dict[str, Any]:
        wait = _MIN_INTERVAL - (time.monotonic() - self._last_call)
        if wait > 0:
            time.sleep(wait)
        self._last_call = time.monotonic()
        try:
            resp = self._http.get(f"{API}/{path}", params=params)
            resp.raise_for_status()
        except httpx.HTTPError as exc:
            raise EurofinError(
                f"The Slovak Register of Financial Statements (registeruz.sk) is unreachable: {exc}"
            ) from exc
        return dict(resp.json())

    def _cached(self, path: str, id_: int) -> dict[str, Any]:
        key = f"sk1-{path}-{id_}"
        cached = self.cache.get(key)
        if cached is None:
            cached = self._get(path, id=id_)
            self.cache.set(key, cached)
        return cached

    def entity(self, ico: str) -> dict[str, Any]:
        """The register's record of a company: name, legal form, statement ids.

        Raises:
            CompanyNotFound: No company with this IČO in the register.
        """
        ico = normalise_ico(ico)
        ids = self._get("uctovne-jednotky", **{"zmenene-od": "2000-01-01", "ico": ico}).get("id") or []
        records = [self._get("uctovna-jednotka", id=i) for i in ids]
        live = [r for r in records if r.get("stav") != "ZMAZANÉ" and r.get("ico")]
        if not live:
            raise CompanyNotFound(ico, source="the Slovak Register of Financial Statements", identifier="IČO")
        if len(live) > 1:  # the same company registered twice: keep every statement
            merged = dict(live[0])
            merged["idUctovnychZavierok"] = sorted(
                {z for r in live for z in r.get("idUctovnychZavierok") or []}
            )
            return merged
        return live[0]

    def search(self, name: str, *, limit: int = 10) -> list[dict[str, str]]:
        """Companies of the trade register whose current name contains every word of ``name``.

        Returns:
            Dicts with ``ico``, ``name``, ``status`` (``"active"`` or ``"closed"``) and
            ``registered``: active companies first, then the shortest names.

        Example:
            >>> RuzClient().search("lidl slovenská")[0]["ico"]  # doctest: +SKIP
            '35793783'
        """
        words = _fold(name).split()
        if not words:
            return []
        try:
            resp = self._http.get(NAMES_API, params={"fullName": name.strip()})
            if resp.status_code == 429:  # too many requests: the limit clears within seconds
                time.sleep(_NAMES_PAUSE)
                resp = self._http.get(NAMES_API, params={"fullName": name.strip()})
            resp.raise_for_status()
            found = resp.json().get("results") or []
        except (httpx.HTTPError, ValueError) as exc:
            raise EurofinError(f"The Slovak register of legal persons (RPO) failed: {exc}") from exc
        rows: dict[str, dict[str, str]] = {}
        for raw in found:
            register = ((raw.get("sourceRegister") or {}).get("value") or {}).get("value")
            current = [n["value"] for n in raw.get("fullNames") or [] if not n.get("validTo")]
            icos = [i["value"] for i in raw.get("identifiers") or [] if not i.get("validTo")]
            if register != _TRADE_REGISTER or not current or not icos:
                continue
            if not all(word in _fold(current[0]) for word in words):  # a former name matched
                continue
            ico = normalise_ico(icos[0])
            rows[ico] = {
                "ico": ico,
                "name": " ".join(str(current[0]).split()),
                "status": "closed" if raw.get("termination") else "active",
                "registered": str(raw.get("establishment") or ""),
            }
        ordered = sorted(rows.values(), key=lambda r: (r["status"] != "active", len(r["name"]), r["name"]))
        return ordered[:limit]

    def list_statements(self, ico: str, entity: dict[str, Any] | None = None) -> list[SlovakStatement]:
        """The company's annual financial statements (interim ones left out), oldest first.

        Each statement record is cached on disk under its id.
        """
        entity = entity or self.entity(ico)
        statements = []
        for sid in entity.get("idUctovnychZavierok") or []:
            record = self._cached("uctovna-zavierka", sid)
            if record.get("typ") not in _ORDINARY or record.get("konsolidovana"):
                continue
            if not (record.get("obdobieOd") and record.get("obdobieDo")):
                continue
            filed = record.get("datumPodania")
            statements.append(
                SlovakStatement(
                    id=int(record["id"]),
                    ico=normalise_ico(ico),
                    period_start=_month_start(record["obdobieOd"]),
                    period_end=_month_end(record["obdobieDo"]),
                    kind=str(record["typ"]),
                    filed=date.fromisoformat(filed) if filed else None,
                    report_ids=tuple(int(i) for i in record.get("idUctovnychVykazov") or []),
                )
            )
        return sorted(statements, key=lambda s: (s.period_end, s.filed or date.min))

    def load_statement(self, statement: SlovakStatement) -> dict[str, Any] | None:
        """The Slovak GAAP form of a statement (see :func:`parse_report`), or ``None`` if none.

        Statements filed as IFRS PDFs, or not published as data, give ``None``.
        """
        for report_id in statement.report_ids:
            parsed = parse_report(self._cached("uctovny-vykaz", report_id))
            if parsed is not None:
                parsed["report_id"] = report_id
                return parsed
        return None
