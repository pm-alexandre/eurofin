"""Client for the annual reports of Latvian companies (Register of Enterprises, open data).

The Register of Enterprises of the Republic of Latvia (Uzņēmumu reģistrs, UR) publishes on the
national open data portal (``data.gov.lv``, CC0, no account or key) the figures of the annual
reports companies file: one dataset of report headers (company number, year, period, rounding,
currency) and one dataset per statement (balance sheet, income statement, cash flow statement),
each a fixed set of normalised columns, since 2006 (lats before 2014, euros since). The register
itself is a separate dataset (company names and legal forms), searchable by name.

The datasets are served by the portal's CKAN DataStore API, which filters rows on the server:
a company's reports cost four small requests, never a bulk download.
"""

from __future__ import annotations

import json
import logging
import re
import time
from dataclasses import dataclass
from datetime import date
from typing import Any

import httpx

from eurofin import __version__
from eurofin.cache import DiskCache
from eurofin.exceptions import CompanyNotFound, EurofinError

logger = logging.getLogger(__name__)

API = "https://data.gov.lv/dati/api/3/action/datastore_search"
SQL_API = "https://data.gov.lv/dati/api/3/action/datastore_search_sql"
DATASET = "https://data.gov.lv/dati/lv/dataset/gada-parskatu-finansu-dati"
USER_AGENT = f"eurofin/{__version__} (+https://github.com/pm-alexandre/eurofin)"
_MIN_INTERVAL = 0.2  # seconds between requests: the portal states no limit, stay polite
_REGCODE = re.compile(r"^\d{11}$")

# DataStore resource ids of the datasets "Uzņēmumu reģistra atvērtie dati" (register) and
# "Gada pārskatu finanšu dati" (annual report figures).
REGISTER = "25e80bf3-f107-4ab4-89ef-251b5b9374e9"
REPORTS = "27fcc5ec-c63b-4bfd-bb08-01f073a52d04"
TABLES = {
    "balance": "50ef4f26-f410-4007-b296-22043ca3dc43",
    "income": "d5fd17ef-d32e-40cb-8399-82b780095af0",
    "cash_flow": "1a11fc29-ba7c-4e5a-8edc-7a28cea24988",
}
# Report types: annual report of a company (UGP), consolidated annual report of a group (UKGP),
# annual report of an association, foundation or other non-profit (BNAGP). Reports converted
# from the format used until 2016 have no type, only a schema name.
COMPANY_TYPES = {"UGP", "BNAGP"}
CONSOLIDATED_TYPES = {"UKGP"}
_LEGACY_SCHEMAS = {
    "DokUGP2008v1": "UGP",
    "DokUKGP2008v1": "UKGP",
    "DokBNAGPv1": "BNAGP",
    "DokBNAGPv3": "BNAGP",
    "DokBNAGPv4": "BNAGP",
}
# Natural persons trading under their own name: left out of name search (personal data).
_PERSON_TYPES = {"IK", "IND"}  # individuālais komersants, individuālais uzņēmums
SCALES = {"ONES": (1, 0), "THOUSANDS": (1000, -3)}  # rounding -> (multiplier, XBRL decimals)


def normalise_regcode(value: str) -> str:
    """Return a Latvian registration number (11 digits), or raise ``ValueError``.

    Example:
        >>> normalise_regcode("4000 303 2949"), normalise_regcode("LV40003032949")
        ('40003032949', '40003032949')
    """
    compact = re.sub(r"[\s.\-/]", "", value).upper().removeprefix("LV")
    if not _REGCODE.match(compact):
        raise ValueError(f"{value!r} is not a Latvian registration number (11 digits, e.g. 40003032949)")
    return compact


@dataclass(frozen=True)
class LatvianReport:
    """The header of one annual report: which company, which year, how its amounts are rounded."""

    id: int
    regcode: str
    kind: str  # "UGP" company, "UKGP" consolidated, "BNAGP" non-profit
    period_start: date | None
    period_end: date
    currency: str
    rounding: str  # "ONES" or "THOUSANDS"
    employees: int | None
    created: str  # when the register converted the report into data (ISO date-time)

    @property
    def fiscal_year(self) -> int:
        """Calendar year of the closing date (January and February closings: the year before)."""
        return self.period_end.year - 1 if self.period_end.month <= 2 else self.period_end.year

    @property
    def consolidated(self) -> bool:
        return self.kind in CONSOLIDATED_TYPES


def _day(value: Any) -> date | None:
    return date.fromisoformat(str(value)[:10]) if value else None


def parse_report_header(record: dict[str, Any]) -> LatvianReport | None:
    """Read one row of the report headers dataset; ``None`` if it cannot be dated or scaled."""
    kind = str(record.get("source_type") or "") or _LEGACY_SCHEMAS.get(str(record.get("source_schema")), "")
    end = _day(record.get("year_ended_on"))
    if (
        not kind
        or end is None
        or record.get("rounded_to_nearest") not in SCALES
        or not record.get("currency")
    ):
        return None
    employees = record.get("employees")
    return LatvianReport(
        id=int(record["id"]),
        regcode=str(record["legal_entity_registration_number"]).zfill(11),
        kind=kind,
        period_start=_day(record.get("year_started_on")),
        period_end=end,
        currency=str(record["currency"]),
        rounding=str(record["rounded_to_nearest"]),
        employees=int(employees) if employees is not None else None,
        created=str(record.get("created_at") or ""),
    )


class UrClient:
    """Reads the Latvian register and annual report figures (no account needed).

    Example:
        >>> client = UrClient()  # doctest: +SKIP
        >>> client.company("40003032949")["name"]  # doctest: +SKIP
        'Akciju sabiedrība "Latvenergo"'
    """

    def __init__(self, cache: DiskCache | None = None, http: httpx.Client | None = None) -> None:
        self.cache = cache or DiskCache()
        self._http = http or httpx.Client(timeout=60, headers={"User-Agent": USER_AGENT})
        self._last_call = 0.0

    def _search(self, resource: str, **params: Any) -> list[dict[str, Any]]:
        query = {"resource_id": resource, "limit": 1000, **params}
        if isinstance(query.get("filters"), dict):
            query["filters"] = json.dumps(query["filters"])
        return self._call(API, query)

    def sql(self, statement: str) -> list[dict[str, Any]]:
        """Run a read-only SQL query on the portal's DataStore (tables are resource ids).

        Example:
            >>> UrClient().sql(f'SELECT COUNT(*) AS n FROM "{REPORTS}"')  # doctest: +SKIP
        """
        return self._call(SQL_API, {"sql": statement})

    def names(self, regcodes: list[str]) -> dict[str, str]:
        """Registered names of some companies: ``{registration number: name}``."""
        names: dict[str, str] = {}
        for start in range(0, len(regcodes), 200):
            chunk = regcodes[start : start + 200]
            for row in self._search(REGISTER, filters={"regcode": chunk}):
                names[str(row["regcode"]).zfill(11)] = str(row.get("name") or "")
        return names

    def _call(self, url: str, query: dict[str, Any]) -> list[dict[str, Any]]:
        wait = _MIN_INTERVAL - (time.monotonic() - self._last_call)
        if wait > 0:
            time.sleep(wait)
        self._last_call = time.monotonic()
        try:
            resp = self._http.get(url, params=query)
            resp.raise_for_status()
            body = resp.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise EurofinError(f"The Latvian open data portal (data.gov.lv) is unreachable: {exc}") from exc
        if not body.get("success"):
            raise EurofinError(f"The Latvian open data portal refused the query: {body.get('error')}")
        return list(body["result"]["records"])

    def company(self, regcode: str) -> dict[str, Any]:
        """The register's record of a company (name, legal form, registration and closing dates).

        Raises:
            CompanyNotFound: No company with this number in the register.
        """
        regcode = normalise_regcode(regcode)
        rows = self._search(REGISTER, filters={"regcode": regcode})
        if not rows:
            raise CompanyNotFound(
                regcode, source="the Latvian Register of Enterprises", identifier="registration number"
            )
        return rows[0]

    def search(self, name: str, *, limit: int = 10) -> list[dict[str, str]]:
        """Find Latvian companies by name in the register (full-text search).

        Returns:
            Dicts with ``regcode``, ``name``, ``form`` (legal form, in Latvian), ``registered``
            and ``status`` (``"active"`` or ``"closed"``), active companies first.

        Example:
            >>> UrClient().search("Rīgas ūdens")[0]["regcode"]  # doctest: +SKIP
            '40103023035'
        """
        rows = self._search(REGISTER, q=name, limit=100)
        rows = [r for r in rows if r.get("type") not in _PERSON_TYPES]
        results = [
            {
                "regcode": str(r["regcode"]).zfill(11),
                "name": str(r.get("name") or ""),
                "form": str(r.get("type_text") or r.get("type") or ""),
                "registered": str(r.get("registered") or "")[:10],
                "status": "closed" if r.get("terminated") else "active",
            }
            for r in rows
        ]
        query = name.casefold()
        results.sort(
            key=lambda r: (
                r["status"] != "active",
                0 if query in r["name"].casefold() else 1,
                len(r["name"]),
            )
        )
        return results[:limit]

    def reports(self, regcode: str) -> list[LatvianReport]:
        """Every annual report of a company converted into data, oldest first."""
        rows = self._search(REPORTS, filters={"legal_entity_registration_number": normalise_regcode(regcode)})
        reports = [r for row in rows if (r := parse_report_header(row)) is not None]
        return sorted(reports, key=lambda r: (r.period_end, r.created, r.id))

    def figures(self, reports: list[LatvianReport]) -> dict[int, dict[str, dict[str, Any]]]:
        """The statements of some reports: ``{report id: {"balance": {...}, "income": {...}, ...}}``.

        A report's statements never change once published: each report is cached on disk.
        A statement the company did not file (small companies need no cash flow statement) is
        missing from the report's dict.
        """
        found: dict[int, dict[str, dict[str, Any]]] = {}
        missing = []
        for report in reports:
            cached = self.cache.get(f"lv1-report-{report.id}")
            if cached is None:
                missing.append(report.id)
            else:
                found[report.id] = cached
        if missing:
            fetched: dict[int, dict[str, dict[str, Any]]] = {i: {} for i in missing}
            for kind, resource in TABLES.items():
                for row in self._search(resource, filters={"statement_id": missing}):
                    fetched[int(row["statement_id"])][kind] = {
                        k: v for k, v in row.items() if k not in ("_id", "statement_id", "file_id")
                    }
            for report_id, statements in fetched.items():
                if statements:  # not cached while the register has not loaded its figures yet
                    self.cache.set(f"lv1-report-{report_id}", statements)
            found.update(fetched)
        return found
