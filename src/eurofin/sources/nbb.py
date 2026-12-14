"""National Bank of Belgium, Central Balance Sheet Office: the annual accounts companies file.

Every Belgian company (and large association) files its annual accounts with the Central Balance
Sheet Office, which publishes them on its free consultation site, https://consult.cbso.nbb.be:
no account, no key. Accounts filed in the structured format (nearly all of them) can be
downloaded as CSV, one line per heading of the Belgian standard format with its official code
(``70`` turnover, ``9904`` profit for the year, ``20/58`` total assets...). eurofin reads those
figures. The NBB allows free reuse of the information on its sites, provided it is kept intact
and the NBB is cited as the source.

The CSV is offered for filings made on the current platform (from 2022, whatever the fiscal
year); older filings exist as PDF or as XBRL only. Group accounts are published as PDF only.
"""

from __future__ import annotations

import csv
import io
import logging
import re
import time
from dataclasses import dataclass, field
from datetime import date
from typing import Any

import httpx

from eurofin import __version__
from eurofin.cache import DiskCache
from eurofin.exceptions import CompanyNotFound, EurofinError

logger = logging.getLogger(__name__)

SITE = "https://consult.cbso.nbb.be"
API = SITE + "/api"
SOURCE = "National Bank of Belgium, Central Balance Sheet Office (consult.cbso.nbb.be)"
USER_AGENT = f"eurofin/{__version__} (+https://github.com/pm-alexandre/eurofin)"
_MIN_INTERVAL = 1.0
_RETRIES = (5.0, 15.0, 45.0)  # waits after "429 Too Many Requests", unless the server says
_REFRESH_DAYS = 7
_CODE = re.compile(r"^\d[\d/A-Z.]*$")  # 70, 9904, 20/58, 70/76A, 10/11...


def normalise_enterprise_number(value: str) -> str:
    """Belgian enterprise number: 10 digits, the last two a modulus-97 check.

    The ``BE`` VAT prefix, dots and spaces may stay; a 9-digit number gets its leading 0.

    Example:
        >>> normalise_enterprise_number("BE 0403.170.701"), normalise_enterprise_number("403170701")
        ('0403170701', '0403170701')
    """
    text = re.sub(r"[\s.-]", "", value.strip().upper())
    if text.startswith("BE"):
        text = text[2:]
    if re.fullmatch(r"\d{9}", text):
        text = "0" + text
    if not re.fullmatch(r"[01]\d{9}", text):
        raise ValueError(
            f"{value!r} is not a Belgian enterprise number: 10 digits starting with 0 or 1 (0403.170.701)."
        )
    if 97 - int(text[:8]) % 97 != int(text[8:]):
        raise ValueError(f"{value!r} is not a valid Belgian enterprise number (wrong check digits).")
    return text


def _day(value: Any) -> date | None:
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


@dataclass(frozen=True)
class BelgianDeposit:
    """One filing listed by the Central Balance Sheet Office."""

    number: str
    id: str
    reference: str
    model: str  # m02-f full model, m81-f abbreviated, m87-f micro... (-p: PDF only)
    model_name: str
    period_start: date | None
    period_end: date
    deposited: date | None
    kind: str  # Initial / Correction
    has_data: bool  # downloadable as CSV (structured accounts filed on the current platform)


@dataclass(frozen=True)
class BelgianAccounts:
    """The figures of one filing, by heading code of the Belgian standard format."""

    deposit: BelgianDeposit
    currency: str
    values: dict[str, float] = field(default_factory=dict)

    @property
    def fiscal_year(self) -> int:
        """The calendar year the period ends in (January-February: the year before)."""
        end = self.deposit.period_end
        return end.year - 1 if end.month <= 2 else end.year


class NbbClient:
    """Client of the Central Balance Sheet Office's public consultation service.

    Example:
        >>> client = NbbClient()  # doctest: +SKIP
        >>> [d.period_end for d in client.deposits("0403170701")][-1]  # doctest: +SKIP
    """

    def __init__(self, cache: DiskCache | None = None, http: httpx.Client | None = None) -> None:
        self.cache = cache or DiskCache()
        self._http = http or httpx.Client(timeout=60, headers={"User-Agent": USER_AGENT})
        self._last_call = 0.0

    def _get(self, path: str, **params: Any) -> httpx.Response:
        for attempt in range(len(_RETRIES) + 1):
            wait = self._last_call + _MIN_INTERVAL - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            try:
                resp = self._http.get(f"{API}{path}", params=params or None)
            except httpx.HTTPError as exc:
                raise EurofinError(
                    f"The National Bank of Belgium's consultation service is unreachable: {exc}"
                ) from exc
            finally:
                self._last_call = time.monotonic()
            if resp.status_code != 429 or attempt == len(_RETRIES):
                break
            delay = _retry_after(resp) or _RETRIES[attempt]
            logger.info("The National Bank of Belgium asks to slow down: waiting %.0f s", delay)
            time.sleep(delay)
        if resp.status_code == 429:
            raise EurofinError(
                "The National Bank of Belgium's consultation service is limiting requests: try again in a "
                "few minutes (figures already read are cached)."
            )
        if resp.status_code >= 500:
            raise EurofinError(
                f"The National Bank of Belgium's consultation service failed ({resp.status_code}): try "
                "again later (it is closed for maintenance some evenings)."
            )
        return resp

    def company(self, number: str) -> dict[str, str]:
        """Name, legal form and legal situation of a company (cached a week).

        Raises:
            CompanyNotFound: The Central Balance Sheet Office knows no company with this number.
        """
        key = f"be-company-{number}"
        cached = self.cache.get(key)
        if cached is not None and _fresh(cached):
            return dict(cached["company"])
        resp = self._get(f"/rs-consult/companies/{number}/EN")
        if resp.status_code in (204, 404) or not resp.content:
            raise CompanyNotFound(
                number, source="the National Bank of Belgium", identifier="enterprise number"
            )
        if resp.status_code >= 400:
            raise EurofinError(
                f"The National Bank of Belgium's consultation service failed ({resp.status_code})."
            )
        company = _company(resp.json())
        self.cache.set(key, {"fetched": date.today().isoformat(), "company": company})
        return company

    def search(self, name: str, *, limit: int = 10) -> list[dict[str, str]]:
        """Companies whose name contains ``name`` (only legal entities: no natural persons).

        Returns:
            Dicts with ``number``, ``name``, ``form``, ``status``, ``postcode`` and ``town``.
        """
        resp = self._get(
            "/rs-consult/companies/search",
            companyName=name,
            language="EN",
            postalCode="",
            phonetic="false",
            exact="false",
        )
        if resp.status_code >= 400:
            raise EurofinError(f"The National Bank of Belgium's search failed ({resp.status_code}).")
        found = [_company(raw) for raw in resp.json() or [] if raw.get("legalFormCode")]
        found.sort(key=lambda c: c["status"] != "normal")
        return found[:limit]

    def deposits(self, number: str) -> list[BelgianDeposit]:
        """Every filing of a company, oldest first (the list is refreshed weekly)."""
        key = f"be-deposits-{number}"
        cached = self.cache.get(key)
        if cached is None or not _fresh(cached):
            raw: list[dict[str, Any]] = []
            page = 0
            while True:
                resp = self._get(
                    "/rs-consult/published-deposits",
                    page=page,
                    size=100,
                    enterpriseNumber=number,
                    sort=["periodEndDate,desc", "depositDate,desc"],
                )
                if resp.status_code >= 400:
                    raise EurofinError(
                        f"The National Bank of Belgium's consultation service failed ({resp.status_code}) "
                        f"listing the filings of {number}."
                    )
                body = resp.json()
                raw.extend(body.get("content") or [])
                if body.get("last", True) or page >= 20:
                    break
                page += 1
            cached = {"fetched": date.today().isoformat(), "deposits": [_slim(d) for d in raw]}
            self.cache.set(key, cached)
        deposits = [d for d in (_deposit(number, raw) for raw in cached["deposits"]) if d is not None]
        return sorted(deposits, key=lambda d: (d.period_end, d.deposited or date.min, d.reference))

    def accounts(self, deposit: BelgianDeposit) -> BelgianAccounts:
        """The figures of a structured filing, by heading code (cached: a filing never changes)."""
        key = f"be1-{deposit.id}"
        cached = self.cache.get(key)
        if cached is None:
            resp = self._get(f"/external/broker/public/deposits/consult/csv/{deposit.id}")
            if resp.status_code >= 400:
                raise EurofinError(
                    f"The National Bank of Belgium serves no data for filing {deposit.reference} "
                    f"({resp.status_code})."
                )
            cached = parse_csv(resp.content)
            self.cache.set(key, cached)
        return BelgianAccounts(
            deposit, cached["currency"], {k: float(v) for k, v in cached["values"].items()}
        )


def parse_csv(content: bytes) -> dict[str, Any]:
    """The currency and the numeric headings of a filing's CSV (its other lines are dropped).

    Example:
        >>> parse_csv(b'"Currency","EUR"\\n"Entity name","X"\\n"70","1234.5"\\n"9904","-12"\\n')
        {'currency': 'EUR', 'values': {'70': 1234.5, '9904': -12.0}}
    """
    text = content.decode("utf-8-sig", errors="replace")
    currency, values = "EUR", {}
    for row in csv.reader(io.StringIO(text)):
        if len(row) < 2:
            continue
        key, raw = row[0].strip(), row[1].strip()
        if key == "Currency" and raw:
            currency = raw
        elif _CODE.match(key):
            try:
                values[key] = float(raw)
            except ValueError:
                continue  # a text heading (names, dates): never kept
    return {"currency": currency, "values": values}


def _retry_after(resp: httpx.Response) -> float | None:
    try:
        return min(float(resp.headers.get("Retry-After", "")), 120.0)
    except ValueError:
        return None


def _fresh(cached: dict[str, Any]) -> bool:
    fetched = _day(cached.get("fetched"))
    return fetched is not None and (date.today() - fetched).days < _REFRESH_DAYS


_SITUATIONS = {"000": "normal"}


def _company(raw: dict[str, Any]) -> dict[str, str]:
    code = str(raw.get("legalSituationCode") or "")
    return {
        "number": str(raw.get("cbe") or ""),
        "name": str(raw.get("name") or ""),
        "form": str(raw.get("legalForm") or ""),
        "status": _SITUATIONS.get(code, str(raw.get("legalSituation") or "")),
        "postcode": str(raw.get("postalCode") or ""),
        "town": str(raw.get("town") or ""),
    }


_KEPT = (
    "id",
    "reference",
    "modelId",
    "modelName",
    "periodStartDate",
    "periodEndDate",
    "depositDate",
    "type",
    "importFileType",
    "migration",
    "status",
)


def _slim(raw: dict[str, Any]) -> dict[str, Any]:
    return {k: raw.get(k) for k in _KEPT}


def _deposit(number: str, raw: dict[str, Any]) -> BelgianDeposit | None:
    period_end = _day(raw.get("periodEndDate"))
    if period_end is None or not raw.get("id") or raw.get("status") not in (None, "PUBLISHED"):
        return None
    return BelgianDeposit(
        number=number,
        id=str(raw["id"]),
        reference=str(raw.get("reference") or ""),
        model=str(raw.get("modelId") or ""),
        model_name=str(raw.get("modelName") or ""),
        period_start=_day(raw.get("periodStartDate")),
        period_end=period_end,
        deposited=_day(raw.get("depositDate")),
        kind=str(raw.get("type") or ""),
        has_data=not raw.get("migration") and raw.get("importFileType") in ("XBRL", "ZIP"),
    )
