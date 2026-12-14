"""Companies House (United Kingdom): company profiles, accounts filings and their iXBRL documents.

The public data API needs a free key: register an application at
https://developer.company-information.service.gov.uk/ and set ``CH_API_KEY``. The key is sent
as HTTP basic authentication, never logged, cached or written to a cassette.

Accounts filed electronically are iXBRL documents (HTML with tagged figures); older or paper
filings are PDF only and carry no data. The facts of each document are cached on disk: a filed
document never changes.
"""

from __future__ import annotations

import logging
import os
import re
import time
from dataclasses import dataclass
from datetime import date
from typing import Any

import httpx

from eurofin import __version__
from eurofin.cache import DiskCache
from eurofin.exceptions import CompanyNotFound, EurofinError
from eurofin.filing import Fact
from eurofin.sources.ixbrl import parse_ixbrl
from eurofin.sources.virk import _dump, load_fact

logger = logging.getLogger(__name__)

API = "https://api.company-information.service.gov.uk"
PUBLIC_PAGE = "https://find-and-update.company-information.service.gov.uk/company/{number}"
USER_AGENT = f"eurofin/{__version__} (+https://github.com/pm-alexandre/eurofin)"
XHTML = "application/xhtml+xml"
_NUMBER = re.compile(r"^(\d{8}|[A-Z]{2}\d{6})$")
_MIN_INTERVAL = 0.55  # the API allows 600 requests per 5 minutes
ACCESS_HELP = (
    "Companies House data needs a free API key: register an application at "
    "https://developer.company-information.service.gov.uk/ (a 'REST' key), then set the CH_API_KEY "
    "environment variable."
)


def normalise_company_number(value: str) -> str:
    """Companies House number: 8 characters, digits or two letters and six digits.

    Example:
        >>> normalise_company_number("GB 445790"), normalise_company_number("sc123456")
        ('00445790', 'SC123456')
    """
    text = re.sub(r"[\s.-]", "", value.strip().upper())
    if text.startswith("GB") and len(text) > 2 and text[2:].isdigit():
        text = text[2:]
    if text.isdigit() and len(text) <= 8:
        text = text.zfill(8)
    elif len(text) > 2 and text[:2].isalpha() and text[2:].isdigit() and len(text) <= 8:
        text = text[:2] + text[2:].zfill(6)
    if not _NUMBER.match(text):
        raise ValueError(
            f"{value!r} is not a Companies House number: 8 digits, or 2 letters and 6 digits (SC123456)."
        )
    return text


@dataclass(frozen=True)
class UKAccountsDocument:
    """One accounts filing (form AA) of a company."""

    number: str
    transaction_id: str
    made_up_to: date  # balance sheet date
    filed: date | None
    description: str  # "accounts-with-accounts-type-full", "...-micro-entity"...
    metadata_url: str | None

    @property
    def kind(self) -> str:
        """Accounts type as filed: full, small, micro-entity, total-exemption-full, dormant..."""
        prefix = "accounts-with-accounts-type-"
        return self.description[len(prefix) :] if self.description.startswith(prefix) else self.description


def _iso(text: Any) -> date | None:
    try:
        return date.fromisoformat(str(text)[:10])
    except ValueError:
        return None


class CompaniesHouseClient:
    """Client of the Companies House public data and document APIs.

    Example:
        >>> client = CompaniesHouseClient()  # doctest: +SKIP
        >>> client.profile("00445790")["company_name"]  # doctest: +SKIP
        'TESCO PLC'
    """

    def __init__(
        self, api_key: str | None = None, cache: DiskCache | None = None, http: httpx.Client | None = None
    ) -> None:
        self._key = api_key if api_key is not None else os.environ.get("CH_API_KEY", "")
        self.cache = cache or DiskCache()
        self._http = http or httpx.Client(timeout=60, headers={"User-Agent": USER_AGENT})
        self._last_call = 0.0

    @property
    def has_key(self) -> bool:
        return bool(self._key)

    def _get(
        self, url: str, *, accept: str = "application/json", redirects: bool = True, **params: Any
    ) -> httpx.Response:
        if not self._key:
            raise EurofinError(ACCESS_HELP)
        wait = _MIN_INTERVAL - (time.monotonic() - self._last_call)
        if wait > 0:
            time.sleep(wait)
        self._last_call = time.monotonic()
        try:
            resp = self._http.get(
                url,
                params=params or None,
                headers={"Accept": accept},
                auth=(self._key, ""),
                follow_redirects=redirects,
            )
        except httpx.HTTPError as exc:
            raise EurofinError(f"Companies House is unreachable: {exc}") from exc
        if resp.status_code == 401:
            raise EurofinError(f"Companies House refused the API key (HTTP 401). {ACCESS_HELP}")
        if resp.status_code == 429:
            raise EurofinError(
                "Companies House rate limit reached (600 requests per 5 minutes): retry later."
            )
        return resp

    def profile(self, number: str) -> dict[str, Any]:
        """The company profile (name, status, type, incorporation date, SIC codes...).

        Raises:
            CompanyNotFound: No company with that number.
        """
        number = normalise_company_number(number)
        resp = self._get(f"{API}/company/{number}")
        if resp.status_code == 404:
            raise CompanyNotFound(number, source="Companies House", identifier="company number")
        resp.raise_for_status()
        data: dict[str, Any] = resp.json()
        return data

    def accounts_filings(self, number: str) -> list[UKAccountsDocument]:
        """Every accounts filing of the company, oldest first."""
        number = normalise_company_number(number)
        documents: list[UKAccountsDocument] = []
        start = 0
        while True:
            resp = self._get(
                f"{API}/company/{number}/filing-history",
                category="accounts",
                items_per_page=100,
                start_index=start,
            )
            if resp.status_code == 404:
                raise CompanyNotFound(number, source="Companies House", identifier="company number")
            resp.raise_for_status()
            body = resp.json()
            items = body.get("items") or []
            for item in items:
                made_up = _iso((item.get("description_values") or {}).get("made_up_date"))
                if item.get("type") != "AA" or made_up is None:
                    continue  # not annual accounts (change of accounting date, etc.)
                documents.append(
                    UKAccountsDocument(
                        number=number,
                        transaction_id=str(item.get("transaction_id") or ""),
                        made_up_to=made_up,
                        filed=_iso(item.get("date")),
                        description=str(item.get("description") or ""),
                        metadata_url=(item.get("links") or {}).get("document_metadata"),
                    )
                )
            start += len(items)
            if not items or start >= int(body.get("total_count") or 0):
                break
        return sorted(documents, key=lambda d: (d.made_up_to, d.filed or date.min, d.transaction_id))

    def facts(self, document: UKAccountsDocument) -> list[Fact] | None:
        """The figures tagged in an accounts document, or ``None`` if it was filed as PDF only."""
        key = f"uk1-{document.number}-{document.transaction_id}"
        cached = self.cache.get(key)
        if cached is not None:
            return None if cached.get("pdf_only") else [load_fact(f) for f in cached["facts"]]
        if not document.metadata_url:
            return None
        resp = self._get(document.metadata_url)
        resp.raise_for_status()
        metadata = resp.json()
        if XHTML not in (metadata.get("resources") or {}):
            self.cache.set(key, {"pdf_only": True})
            return None
        content_url = (metadata.get("links") or {}).get("document") or f"{document.metadata_url}/content"
        resp = self._get(content_url, accept=XHTML, redirects=False)
        if resp.is_redirect:
            # Documents are served from a storage bucket: follow without the API key.
            location = resp.headers["Location"]
            try:
                resp = self._http.get(location, headers={"Accept": XHTML})
            except httpx.HTTPError as exc:
                raise EurofinError(f"Companies House document store is unreachable: {exc}") from exc
        resp.raise_for_status()
        facts = parse_ixbrl(resp.content)
        self.cache.set(key, {"facts": [_dump(f) for f in facts]})
        return facts

    def search(self, name: str, *, limit: int = 10) -> list[dict[str, str]]:
        """Companies whose name matches ``name`` (Companies House search), active ones first.

        Returns:
            Dicts with ``number``, ``name``, ``status``, ``type``, ``created`` and ``address``.
        """
        resp = self._get(f"{API}/search/companies", q=name, items_per_page=min(max(limit * 2, 10), 100))
        resp.raise_for_status()
        results = [
            {
                "number": str(item.get("company_number") or ""),
                "name": str(item.get("title") or ""),
                "status": str(item.get("company_status") or ""),
                "type": str(item.get("company_type") or ""),
                "created": str(item.get("date_of_creation") or ""),
                "address": str(item.get("address_snippet") or ""),
            }
            for item in resp.json().get("items") or []
        ]
        results.sort(key=lambda r: r["status"] != "active")
        return results[:limit]
