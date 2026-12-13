"""Client for the INPI "comptes annuels" API (Registre national des entreprises).

Annual accounts filed by French companies with the commercial courts are keyed in by INPI
("bilans saisis") and served as JSON. Access needs a free INPI account with API access;
credentials are read from the ``INPI_USERNAME`` and ``INPI_PASSWORD`` environment variables
and are never logged, cached or written anywhere.

Reference: INPI, "Accéder aux comptes annuels PDF et saisis associés à une entreprise",
technical documentation, version 5, June 2025.
"""

from __future__ import annotations

import logging
import os
import time
from dataclasses import dataclass, field
from datetime import date
from typing import Any

import httpx

from eurofin import __version__
from eurofin.cache import DiskCache
from eurofin.exceptions import CompanyNotFound, EurofinError
from eurofin.sources.xbrl_filings import _retry_delay

logger = logging.getLogger(__name__)

BASE_URL = "https://registre-national-entreprises.inpi.fr"
USER_AGENT = f"eurofin/{__version__} (+https://github.com/pm-alexandre/eurofin)"
ACCOUNT_HELP = "https://data.inpi.fr/content/editorial/Acces_API_Entreprises"

_MIN_INTERVAL = 0.5
_MAX_RETRIES = 4
_RETRY_STATUSES = {429, 500, 502, 503, 504}

# "codeSaisie": accounts keyed in (possibly with remarks) or not keyed in, and why.
KEYED_CODES = {"0", "1", "1A", "6"}  # after _entry_code normalisation
NOT_KEYED_REASONS = {
    "2": "an asset, liability or income statement page is empty",
    "3": "incomplete (pages missing, IFRS accounts included)",
    "4": "not detailed (only totals and subtotals)",
    "5": "duplicate filing",
    "7": "interim accounts or provisional situation",
    "8": "illegible",
    "9": "illegible (handwritten)",
    "10": "illegible",
    "11": "illegible (scanned askew or cropped)",
    "12": "illegible",
    "13": "illegible",
    "14": "filed before 2017 or fiscal year before 2016",
    "15": "liquidation closing accounts",
    "16": "postponement order of the general meeting",
    "17": "refusal to postpone the general meeting",
    "18": "tax return",
    "19": "not annual accounts",
    "20": "real-estate company",
    "21": "foreign company",
    "22": "inconsistent confidentiality declaration",
    "23": "mixed documents",
    "24": "unreadable PDF",
}
# "codeConfidentialite": what the company chose not to publish (articles L. 232-25 and R. 123-111-1).
CONFIDENTIALITY = {
    "0": "public",
    "1": "confidential accounts: no figures are published",
    "2": "confidential income statement",
    "3": "simplified publication",
    "4": "confidential income statement and auditor's report",
}


class InpiError(EurofinError):
    """Problem with the INPI API: missing or refused credentials, unknown company."""


@dataclass(frozen=True, slots=True)
class InpiAccounts:
    """One set of annual accounts keyed in by INPI ("bilan saisi").

    Attributes:
        id: INPI document id.
        siren: Company SIREN (9 digits).
        name: Company name as filed.
        period_end: Closing date of the fiscal year.
        months: Length of the fiscal year in months (12 except first or changed years).
        kind: ``"C"`` complete, ``"S"`` simplified, ``"K"`` consolidated, ``"B"`` bank,
            ``"A"`` insurance, ``"AC"``/``"AS"`` agricultural.
        currency: ISO currency of the amounts.
        filed_on: Filing date with the commercial court.
        entry_code: INPI "codeSaisie" (see :data:`KEYED_CODES`, :data:`NOT_KEYED_REASONS`).
        processing_info: INPI "infoTraitement" remarks, if any.
        confidentiality: INPI "codeConfidentialite" (see :data:`CONFIDENTIALITY`).
        values: ``{(page, code): {"m1": amount or None, ...}}`` as keyed in.
    """

    id: str
    siren: str
    name: str
    period_end: date
    months: int | None
    kind: str
    currency: str
    filed_on: date | None
    entry_code: str
    processing_info: str
    confidentiality: str
    values: dict[tuple[int, str], dict[str, float | None]] = field(repr=False)

    @property
    def fiscal_year(self) -> int:
        """Calendar year of the closing date (January and February closings: the year before).

        Example:
            >>> accounts.fiscal_year  # doctest: +SKIP
            2023
        """
        return self.period_end.year - 1 if self.period_end.month <= 2 else self.period_end.year

    @property
    def keyed_in(self) -> bool:
        """True if INPI keyed in the figures (False: only the identity block is available)."""
        return self.entry_code in KEYED_CODES

    def amount(self, page: int, code: str, column: str) -> float | None:
        """Amount of a cerfa line, or ``None`` if not reported.

        Example:
            >>> accounts.amount(3, "FJ", "m3")  # revenue of complete accounts  # doctest: +SKIP
            1250000.0
        """
        return self.values.get((page, code), {}).get(column)

    @classmethod
    def from_api(cls, entry: dict[str, Any]) -> InpiAccounts:
        """Parse one ``bilansSaisis`` entry of the INPI API."""
        bilan = (entry.get("bilanSaisi") or {}).get("bilan") or {}
        ident = bilan.get("identite") or {}
        values: dict[tuple[int, str], dict[str, float | None]] = {}
        for page in (bilan.get("detail") or {}).get("pages") or []:
            number = int(page["numero"])
            for line in page.get("liasses") or []:
                values[(number, str(line["code"]))] = {
                    m: parse_amount(line.get(m)) for m in ("m1", "m2", "m3", "m4")
                }
        closing = ident.get("dateClotureExercice") or entry.get("dateCloture")
        if not closing:
            raise ValueError(f"INPI accounts {entry.get('id')} have no closing date")
        months = ident.get("dureeExerciceN")
        filed = ident.get("dateDepot") or entry.get("dateDepot")
        return cls(
            id=str(entry["id"]).strip(),
            siren=str(entry.get("siren") or ident.get("siren", "")).strip(),
            name=str(ident.get("denomination") or entry.get("denomination") or "").strip(),
            period_end=date.fromisoformat(closing),
            # 0 or blank: not keyed in
            months=int(months) if months and str(months).strip().isdigit() and int(months) > 0 else None,
            kind=str(ident.get("codeTypeBilan") or entry.get("typeBilan") or "").strip(),
            currency=str(ident.get("codeDevise") or "EUR").strip() or "EUR",
            filed_on=date.fromisoformat(filed) if filed else None,
            entry_code=_entry_code(ident.get("codeSaisie", "")),
            processing_info=str(ident.get("infoTraitement") or "").strip(),
            confidentiality=str(ident.get("codeConfidentialite", "0")).strip() or "0",
            values=values,
        )


def parse_amount(raw: Any) -> float | None:
    """Parse an INPI amount such as ``"-000000001127414"``; empty means not reported.

    Example:
        >>> parse_amount("-000000001127414"), parse_amount("000000000001220"), parse_amount("")
        (-1127414.0, 1220.0, None)
    """
    if raw is None:
        return None
    text = str(raw).strip()
    if not text:
        return None
    return float(int(text))


class InpiClient:
    """Client for the INPI annual-accounts API.

    Args:
        username: INPI account e-mail. Defaults to the ``INPI_USERNAME`` environment variable.
        password: INPI password. Defaults to the ``INPI_PASSWORD`` environment variable.
        cache: Cache for keyed-in accounts. Defaults to the user cache directory.
        http: Optional pre-configured ``httpx.Client`` (useful for tests).

    Example:
        >>> client = InpiClient()  # reads INPI_USERNAME / INPI_PASSWORD  # doctest: +SKIP
        >>> [a.fiscal_year for a in client.list_accounts("552081317")]  # doctest: +SKIP
    """

    def __init__(
        self,
        username: str | None = None,
        password: str | None = None,
        cache: DiskCache | None = None,
        http: httpx.Client | None = None,
    ) -> None:
        self._username = username or os.environ.get("INPI_USERNAME", "")
        self._password = password or os.environ.get("INPI_PASSWORD", "")
        self.cache = cache or DiskCache()
        self._http = http or httpx.Client(
            base_url=BASE_URL, timeout=60, follow_redirects=True, headers={"User-Agent": USER_AGENT}
        )
        self._token: str | None = None
        self._last_call = 0.0

    def __repr__(self) -> str:  # never show credentials
        return f"InpiClient(username={'set' if self._username else 'missing'})"

    def _login(self) -> None:
        if not (self._username and self._password):
            raise InpiError(
                "INPI credentials are missing: set the INPI_USERNAME (your INPI account e-mail) and "
                "INPI_PASSWORD environment variables. A free account with API access is needed: "
                f"{ACCOUNT_HELP}"
            )
        resp = self._http.post(
            "/api/sso/login", json={"username": self._username, "password": self._password}
        )
        if resp.status_code in (401, 403):
            raise InpiError(
                "INPI refused the login: check INPI_USERNAME and INPI_PASSWORD, and that API access "
                f"is enabled on your INPI account ({ACCOUNT_HELP})."
            )
        resp.raise_for_status()
        token = resp.json().get("token")
        if not token:
            raise InpiError("INPI login succeeded but returned no token; the API may have changed.")
        self._token = str(token)
        logger.info("Logged in to the INPI API")

    def _get(self, path: str) -> httpx.Response:
        """Authenticated GET with polite spacing, one re-login on 401, retries on 429/5xx."""
        relogged = False
        for attempt in range(_MAX_RETRIES + 1):
            if self._token is None:
                self._login()
            wait = _MIN_INTERVAL - (time.monotonic() - self._last_call)
            if wait > 0:
                time.sleep(wait)
            self._last_call = time.monotonic()
            resp = self._http.get(path, headers={"Authorization": f"Bearer {self._token}"})
            if resp.status_code == 401 and not relogged:  # token expired
                self._token, relogged = None, True
                continue
            if resp.status_code in _RETRY_STATUSES and attempt < _MAX_RETRIES:
                backoff = _retry_delay(attempt, resp)
                logger.warning("INPI: HTTP %s on %s, retrying in %.0fs", resp.status_code, path, backoff)
                time.sleep(backoff)
                continue
            if resp.status_code == 403:
                raise InpiError(
                    "INPI refused access to annual accounts: check that API access is enabled on your "
                    f"INPI account ({ACCOUNT_HELP})."
                )
            resp.raise_for_status()
            return resp
        raise AssertionError("unreachable")  # pragma: no cover

    def list_accounts(self, siren: str) -> list[InpiAccounts]:
        """Return every keyed-in set of annual accounts of a company, newest closing first.

        Deleted documents are skipped. Each entry is cached on disk under its INPI id.

        Args:
            siren: 9-digit SIREN.

        Example:
            >>> [a.period_end for a in InpiClient().list_accounts("552081317")]  # doctest: +SKIP
        """
        siren = normalise_siren(siren)
        try:
            resp = self._get(f"/api/companies/{siren}/attachments")
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 404:  # public bodies, associations... are not in the RNE
                raise CompanyNotFound(
                    siren, source="the French company register (RNE)", identifier="SIREN"
                ) from exc
            raise
        entries = resp.json().get("bilansSaisis") or []
        accounts = []
        for entry in entries:
            if entry.get("deleted"):
                continue
            self.cache.set(f"inpi-{str(entry['id']).strip()}", entry)
            try:
                accounts.append(InpiAccounts.from_api(entry))
            except (KeyError, ValueError) as exc:
                logger.warning("INPI: skipping unreadable accounts %s: %s", entry.get("id"), exc)
        return sorted(accounts, key=lambda a: (a.period_end, a.filed_on or date.min), reverse=True)


def normalise_siren(value: str) -> str:
    """Return the 9-digit SIREN, accepting spaces and a 14-digit SIRET.

    Example:
        >>> normalise_siren("552 081 317"), normalise_siren("55208131700012")
        ('552081317', '552081317')
    """
    compact = "".join(value.split())
    if not compact.isdigit() or len(compact) not in (9, 14):
        raise ValueError(f"{value!r} is not a SIREN (9 digits) or SIRET (14 digits)")
    return compact[:9]


def is_siren(value: str) -> bool:
    """True if ``value`` looks like a SIREN or SIRET.

    Example:
        >>> is_siren("552 081 317"), is_siren("Michelin")
        (True, False)
    """
    try:
        normalise_siren(value)
    except ValueError:
        return False
    return True


def _entry_code(raw: object) -> str:
    """Normalise INPI's "codeSaisie": the API sends "01" or "1", "00" or "0", "1A"...

    Example:
        >>> [_entry_code(c) for c in ("01", "00", "1A", " 06 ", "12")]
        ['1', '0', '1A', '6', '12']
    """
    code = str(raw or "").strip().upper()
    head = code.rstrip("ABCDEFGHIJKLMNOPQRSTUVWXYZ")
    return (head.lstrip("0") or "0") + code[len(head) :] if head.isdigit() else code
