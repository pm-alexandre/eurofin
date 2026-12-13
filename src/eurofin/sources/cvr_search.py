"""Search Danish companies by name in the CVR register (Det Centrale Virksomhedsregister).

The register's system-to-system service needs free credentials from the Danish Business
Authority (ask cvrselvbetjening@erst.dk for "CVR API access"); they are read from the
``CVR_USERNAME`` and ``CVR_PASSWORD`` environment variables and never logged or cached.
Looking companies up by CVR number, and reading their reports, needs no credentials.

The service is an Elasticsearch index of company records whose history is kept: names,
addresses and industries are lists of entries, the current one having no end date
(``periode.gyldigTil``).
"""

from __future__ import annotations

import logging
import os
import time
from typing import Any

import httpx

from eurofin.exceptions import EurofinError
from eurofin.sources.virk import USER_AGENT

logger = logging.getLogger(__name__)

SEARCH_URL = "http://distribution.virk.dk/cvr-permanent/virksomhed/_search"
_MIN_INTERVAL = 0.5
_FIELDS = [
    "Vrvirksomhed.cvrNummer",
    "Vrvirksomhed.navne",
    "Vrvirksomhed.beliggenhedsadresse",
    "Vrvirksomhed.hovedbranche",
    "Vrvirksomhed.virksomhedsform",
    "Vrvirksomhed.virksomhedsstatus",
    "Vrvirksomhed.virksomhedMetadata",
]
ACCESS_HELP = (
    "Searching Danish companies by name needs free credentials for the CVR register: ask the "
    "Danish Business Authority (cvrselvbetjening@erst.dk, subject 'CVR API access'), then set "
    "the CVR_USERNAME and CVR_PASSWORD environment variables. Without them, look the CVR number "
    "up on https://datacvr.virk.dk and use DK:<number>."
)


class CvrCredentialsMissing(EurofinError):
    """No CVR register credentials in the environment."""


class DanishCompanySearch:
    """Search Danish companies by name (needs CVR register credentials).

    Example:
        >>> DanishCompanySearch().search("lego", limit=1)  # doctest: +SKIP
        [{'cvr': '54562519', 'name': 'LEGO A/S', 'city': 'Billund', ...}]
    """

    def __init__(
        self, username: str | None = None, password: str | None = None, http: httpx.Client | None = None
    ) -> None:
        self._username = username or os.environ.get("CVR_USERNAME", "")
        self._password = password or os.environ.get("CVR_PASSWORD", "")
        self._http = http or httpx.Client(timeout=60, headers={"User-Agent": USER_AGENT})
        self._last_call = 0.0

    @property
    def available(self) -> bool:
        """True if credentials are configured."""
        return bool(self._username and self._password)

    def search(self, name: str, *, limit: int = 10) -> list[dict[str, Any]]:
        """Companies whose name contains every word of ``name``, active ones first.

        Each result has ``cvr``, ``name``, ``form`` (A/S, APS...), ``postcode``, ``city``,
        ``industry`` and ``status`` (``"NORMAL"`` for an active company).

        Raises:
            CvrCredentialsMissing: ``CVR_USERNAME`` / ``CVR_PASSWORD`` are not set.
            EurofinError: The register refused the credentials or is unreachable.
        """
        if not self.available:
            raise CvrCredentialsMissing(ACCESS_HELP)
        body = {
            "query": {"match": {"Vrvirksomhed.navne.navn": {"query": name, "operator": "and"}}},
            "_source": _FIELDS,
            "size": min(max(limit * 3, 10), 100),  # several per company: historical names match too
        }
        wait = _MIN_INTERVAL - (time.monotonic() - self._last_call)
        if wait > 0:
            time.sleep(wait)
        self._last_call = time.monotonic()
        try:
            resp = self._http.post(SEARCH_URL, json=body, auth=(self._username, self._password))
        except httpx.HTTPError as exc:
            raise EurofinError(f"The CVR register (virk.dk) is unreachable: {exc}") from exc
        if resp.status_code in (401, 403):
            raise EurofinError(
                "The CVR register refused the credentials: check CVR_USERNAME and CVR_PASSWORD "
                "(access may also be limited to the IP addresses you registered)."
            )
        if resp.status_code >= 400:
            raise EurofinError(f"The CVR register answered HTTP {resp.status_code} to the search.")
        hits = resp.json().get("hits", {}).get("hits", [])
        results = [r for h in hits if (r := parse_company(h.get("_source", {}))) is not None]
        unique = list({r["cvr"]: r for r in results}.values())
        unique.sort(key=lambda r: (r["status"] != "NORMAL", _name_rank(name, r["name"])))
        return unique[:limit]


def parse_company(source: dict[str, Any]) -> dict[str, Any] | None:
    """Current name, address, industry, form and status of one company record."""
    company = source.get("Vrvirksomhed") or {}
    cvr = company.get("cvrNummer")
    if cvr is None:
        return None
    meta = company.get("virksomhedMetadata") or {}
    name = (meta.get("nyesteNavn") or {}).get("navn") or (_current(company.get("navne")) or {}).get("navn")
    address = meta.get("nyesteBeliggenhedsadresse") or _current(company.get("beliggenhedsadresse")) or {}
    industry = meta.get("nyesteHovedbranche") or _current(company.get("hovedbranche")) or {}
    form = meta.get("nyesteVirksomhedsform") or _current(company.get("virksomhedsform")) or {}
    status = meta.get("sammensatStatus") or (_current(company.get("virksomhedsstatus")) or {}).get("status")
    postcode = address.get("postnummer")
    return {
        "cvr": f"{int(cvr):08d}",
        "name": name or "",
        "form": form.get("kortBeskrivelse") or "",
        "postcode": "" if postcode is None else str(postcode),
        "city": address.get("postdistrikt") or address.get("bynavn") or "",
        "industry": industry.get("branchetekst") or "",
        "status": _status(status),
    }


def _status(status: Any) -> str:
    # "Aktiv"/"NORMAL" mean active, whatever field the record carries.
    text = str(status or "").upper()
    return "NORMAL" if text in ("NORMAL", "AKTIV") else text


def _current(entries: Any) -> dict[str, Any] | None:
    """The entry without an end date, else the one that ended last."""
    if not isinstance(entries, list):
        return None
    records: list[dict[str, Any]] = [e for e in entries if isinstance(e, dict)]
    if not records:
        return None
    open_ended = [e for e in records if not (e.get("periode") or {}).get("gyldigTil")]
    if open_ended:
        return open_ended[-1]
    return max(records, key=lambda e: str((e.get("periode") or {}).get("gyldigTil")))


def _name_rank(query: str, name: str) -> int:
    q, n = query.strip().casefold(), name.casefold()
    return 0 if n == q else 1 if n.startswith(q) else 2
