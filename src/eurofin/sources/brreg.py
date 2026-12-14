"""Client for Norwegian annual accounts published by the Brønnøysund Register Centre.

Every Norwegian limited company (AS, ASA) and most other companies file annual accounts with
the Register of Company Accounts (*Regnskapsregisteret*), which publishes the key figures of the
last three years filed through a free API, with no account or key
(``data.brreg.no/regnskapsregisteret``, Norwegian Licence for Open Government Data, NLOD): income
statement from operating revenue to profit for the year, balance sheet from fixed and current
assets to equity and debt. Both the company's own accounts (*SELSKAP*) and, for a parent company,
the group accounts (*KONSERN*) are given, in the currency of the accounts (NOK, sometimes USD or
EUR), in whole units.

Companies are identified by their organisation number (*organisasjonsnummer*): 9 digits, the last
a check digit. Names are searched in the Central Coordinating Register for Legal Entities
(*Enhetsregisteret*), also open.
"""

from __future__ import annotations

import logging
import re
import time
from dataclasses import dataclass
from datetime import date
from typing import Any

import httpx

from eurofin import __version__
from eurofin.cache import DiskCache
from eurofin.exceptions import EurofinError

logger = logging.getLogger(__name__)

ACCOUNTS_API = "https://data.brreg.no/regnskapsregisteret/regnskap/{orgnr}"
REGISTER_API = "https://data.brreg.no/enhetsregisteret/api/enheter"
SOURCE = "https://data.brreg.no/regnskapsregisteret/regnskap/"
USER_AGENT = f"eurofin/{__version__} (+https://github.com/pm-alexandre/eurofin)"
_WEIGHTS = (3, 2, 7, 6, 5, 4, 3, 2)
_MIN_INTERVAL = 0.2  # be polite: at most five requests a second
_REFRESH_DAYS = 7  # a new year's accounts can be filed any day
# Sole proprietorships are people: their name is the owner's name, never shown or searched.
SOLE_PROPRIETORSHIP = "ENK"


def normalise_orgnr(value: str) -> str:
    """Return a Norwegian organisation number as 9 digits, or raise ``ValueError``.

    Spaces and a ``NO`` prefix are dropped, and the check digit (modulus 11) is verified.

    Example:
        >>> normalise_orgnr("923 609 016"), normalise_orgnr("NO923609016")
        ('923609016', '923609016')
    """
    compact = re.sub(r"[\s.\-]", "", value).upper().removeprefix("NO").removesuffix("MVA")
    if not re.fullmatch(r"\d{9}", compact):
        raise ValueError(f"{value!r} is not a Norwegian organisation number (9 digits, e.g. 923609016)")
    remainder = sum(int(d) * w for d, w in zip(compact[:8], _WEIGHTS, strict=True)) % 11
    check = 0 if remainder == 0 else 11 - remainder
    if check == 10 or check != int(compact[8]):
        raise ValueError(f"{value!r} is not a valid Norwegian organisation number: its check digit is wrong")
    return compact


@dataclass(frozen=True)
class NorwegianAccounts:
    """One set of annual accounts: the company's own (``consolidated=False``) or its group's."""

    orgnr: str
    id: int
    consolidated: bool
    period_start: date
    period_end: date
    currency: str
    rules: str  # accounting rules: "regnskapslovenAlminneligRegler", "IFRS", "forenkletAnvendelseIFRS"...
    small: bool  # simplified rules for small companies
    values: dict[str, float]  # dotted path in the published document -> amount as published

    @property
    def fiscal_year(self) -> int:
        """The calendar year the period ends in (January-February: the year before)."""
        end = self.period_end
        return end.year - 1 if end.month <= 2 else end.year


def _flatten(node: dict[str, Any], prefix: str = "") -> dict[str, float]:
    found: dict[str, float] = {}
    for key, value in node.items():
        if isinstance(value, dict):
            found.update(_flatten(value, f"{prefix}{key}."))
        elif isinstance(value, int | float) and not isinstance(value, bool):
            found[f"{prefix}{key}"] = float(value)
    return found


def parse_accounts(raw: dict[str, Any]) -> NorwegianAccounts:
    """One element of the API's response, flattened to dotted paths.

    Example:
        >>> raw = {"id": 1, "regnskapstype": "SELSKAP", "virksomhet": {"organisasjonsnummer": "923609016"},
        ...        "regnskapsperiode": {"fraDato": "2024-01-01", "tilDato": "2024-12-31"}, "valuta": "NOK",
        ...        "regnkapsprinsipper": {}, "eiendeler": {"sumEiendeler": 10.0}}
        >>> parse_accounts(raw).values
        {'eiendeler.sumEiendeler': 10.0}
    """
    values: dict[str, float] = {}
    for part in ("resultatregnskapResultat", "eiendeler", "egenkapitalGjeld"):
        if isinstance(raw.get(part), dict):
            values.update(_flatten(raw[part], f"{part}."))
    principles = raw.get("regnkapsprinsipper") or {}  # sic: the API's spelling
    period = raw["regnskapsperiode"]
    return NorwegianAccounts(
        orgnr=str(raw["virksomhet"]["organisasjonsnummer"]),
        id=int(raw["id"]),
        consolidated=raw.get("regnskapstype") == "KONSERN",
        period_start=date.fromisoformat(period["fraDato"]),
        period_end=date.fromisoformat(period["tilDato"]),
        currency=str(raw.get("valuta") or "NOK"),
        rules=str(principles.get("regnskapsregler") or ""),
        small=bool(principles.get("smaaForetak")),
        values=values,
    )


class BrregClient:
    """Reads Norwegian annual accounts and the register of legal entities (data.brreg.no).

    Accounts are cached on disk for a week (new accounts are filed all year round).

    Example:
        >>> [a.fiscal_year for a in BrregClient().accounts("923609016")]  # doctest: +SKIP
        [2023, 2024, 2025, 2023, 2024, 2025]
    """

    def __init__(self, cache: DiskCache | None = None, http: httpx.Client | None = None) -> None:
        self.cache = cache or DiskCache()
        self._http = http or httpx.Client(timeout=60, headers={"User-Agent": USER_AGENT})
        self._last_call = 0.0

    def _get(self, url: str, params: dict[str, Any] | None = None) -> httpx.Response:
        wait = _MIN_INTERVAL - (time.monotonic() - self._last_call)
        if wait > 0:
            time.sleep(wait)
        self._last_call = time.monotonic()
        try:
            return self._http.get(url, params=params)
        except httpx.HTTPError as exc:
            raise EurofinError(
                f"The Brønnøysund Register Centre (data.brreg.no) cannot be reached: {exc}"
            ) from exc

    def accounts(self, orgnr: str) -> list[NorwegianAccounts]:
        """Every set of accounts published for the company (the last three years, company and group).

        Returns ``[]`` when the company has filed no accounts.
        """
        orgnr = normalise_orgnr(orgnr)
        key = f"no1-{orgnr}"
        cached = self.cache.get(key)
        today = date.today()
        if cached is not None and (today - date.fromisoformat(cached["fetched"])).days <= _REFRESH_DAYS:
            documents = cached["documents"]
        else:
            resp = self._get(ACCOUNTS_API.format(orgnr=orgnr))
            if resp.status_code == 404:
                documents = []
            elif resp.status_code == 500:  # not cached: it may also be a passing failure
                raise EurofinError(
                    f"The Register of Company Accounts (data.brreg.no) returns an error for {orgnr}. It "
                    "does so for banks, insurers and other financial institutions, whose accounts follow "
                    "other rules and are not published through its API; otherwise, try again later."
                )
            else:
                try:
                    resp.raise_for_status()
                    documents = resp.json()
                except (httpx.HTTPError, ValueError) as exc:
                    raise EurofinError(
                        f"The Register of Company Accounts (data.brreg.no) failed for {orgnr}: {exc}"
                    ) from exc
            self.cache.set(key, {"fetched": today.isoformat(), "documents": documents})
        return [parse_accounts(doc) for doc in documents if isinstance(doc, dict)]

    def entity(self, orgnr: str) -> dict[str, str] | None:
        """Name, legal form and status of a registered entity, or ``None`` if unknown.

        Example:
            >>> BrregClient().entity("923609016")["name"]  # doctest: +SKIP
            'EQUINOR ASA'
        """
        orgnr = normalise_orgnr(orgnr)
        key = f"no-entity-{orgnr}"
        cached = self.cache.get(key)
        if cached is not None:
            return dict(cached) if cached else None
        resp = self._get(f"{REGISTER_API}/{orgnr}")
        if resp.status_code in (404, 410):
            self.cache.set(key, {})
            return None
        try:
            resp.raise_for_status()
            found = _entity(resp.json())
        except (httpx.HTTPError, ValueError, KeyError) as exc:
            raise EurofinError(f"The Norwegian register of legal entities failed for {orgnr}: {exc}") from exc
        self.cache.set(key, found)
        return found

    def search(self, name: str, *, limit: int = 10) -> list[dict[str, str]]:
        """Companies whose name contains ``name`` (sole proprietorships excluded).

        Returns:
            Dicts with ``number``, ``name``, ``form``, ``status`` and ``registered``.

        Example:
            >>> BrregClient().search("equinor asa")[0]["number"]  # doctest: +SKIP
            '923609016'
        """
        if not name.strip():
            return []
        resp = self._get(REGISTER_API, {"navn": name.strip(), "size": min(max(limit * 3, 20), 100)})
        try:
            resp.raise_for_status()
            units = resp.json().get("_embedded", {}).get("enheter", [])
        except (httpx.HTTPError, ValueError) as exc:
            raise EurofinError(f"The Norwegian register of legal entities failed: {exc}") from exc
        found = [e for raw in units if (e := _entity(raw))["form"] != SOLE_PROPRIETORSHIP]
        return found[:limit]


def _entity(raw: dict[str, Any]) -> dict[str, str]:
    form = str((raw.get("organisasjonsform") or {}).get("kode") or "")
    bankrupt = (
        raw.get("konkurs")
        or raw.get("underAvvikling")
        or raw.get("underTvangsavviklingEllerTvangsopplosning")
    )
    deleted = raw.get("slettedato")
    return {
        "number": str(raw["organisasjonsnummer"]),
        "name": "" if form == SOLE_PROPRIETORSHIP else str(raw.get("navn") or ""),
        "form": form,
        "status": "deleted" if deleted else "in liquidation or bankrupt" if bankrupt else "active",
        "registered": str(raw.get("registreringsdatoEnhetsregisteret") or raw.get("stiftelsesdato") or ""),
        "activity": str((raw.get("naeringskode1") or {}).get("kode") or ""),  # NACE (SN2007) code
        "employees": str(raw.get("antallAnsatte") or "") if raw.get("harRegistrertAntallAnsatte") else "",
    }
