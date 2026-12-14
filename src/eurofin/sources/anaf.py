"""Client for the key figures of Romanian annual accounts published by ANAF.

Every Romanian company files its annual financial statements with the tax administration
(ANAF), which publishes about twenty indicators of each through a free web service, with no
account or key (``webservicesp.anaf.ro/bilant``, from fiscal year 2019), and as yearly bulk files
on data.gov.ro (CC BY 4.0, from 2008). The indicators are read from the filed forms: fixed and
current assets, stocks, receivables, cash, prepaid expenses, debts, deferred income,
provisions, equity, subscribed capital, net turnover, total income and expenses, gross and net
profit or loss, average headcount. Amounts are in lei (RON), whole units.

Companies are identified by their fiscal code (CUI, *cod unic de identificare*): 2 to 10 digits,
the last a check digit, sometimes written with the VAT prefix ``RO``.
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

API = "https://webservicesp.anaf.ro/bilant"
SOURCE = "https://data.gov.ro/dataset?q=situatii+financiare"
USER_AGENT = f"eurofin/{__version__} (+https://github.com/pm-alexandre/eurofin)"
FIRST_YEAR = 2019  # the web service serves fiscal years 2019 onwards
_MIN_INTERVAL = 1.05  # ANAF asks for at most one request per second
_WEIGHTS = (7, 5, 3, 2, 1, 7, 5, 3, 2)
_REFRESH_DAYS = 30  # recent years may be refiled or corrected
_EMPTY_REFRESH_DAYS = 7  # a year not published yet may be soon


def normalise_cui(value: str) -> str:
    """Return a Romanian fiscal code (CUI) as digits, or raise ``ValueError``.

    The ``RO`` VAT prefix and separators are dropped, and the check digit is verified.

    Example:
        >>> normalise_cui("RO 160796"), normalise_cui("10874881")
        ('160796', '10874881')
    """
    compact = re.sub(r"[\s.\-/]", "", value).upper().removeprefix("RO")
    if not re.fullmatch(r"\d{2,10}", compact) or compact.startswith("0"):
        raise ValueError(f"{value!r} is not a Romanian fiscal code (CUI: 2 to 10 digits, e.g. 160796)")
    body, check = compact[:-1].zfill(9), int(compact[-1])
    expected = sum(int(d) * w for d, w in zip(body, _WEIGHTS, strict=True)) * 10 % 11 % 10
    if expected != check:
        raise ValueError(f"{value!r} is not a valid Romanian fiscal code: its check digit is wrong")
    return compact


@dataclass(frozen=True)
class RomanianAccounts:
    """The indicators of one company's annual accounts for one fiscal year (calendar year)."""

    cui: str
    year: int
    name: str
    caen: str  # activity code (CAEN rev. 2)
    activity: str
    indicators: dict[str, float]  # "I1".."I20" -> value as published

    @property
    def period_start(self) -> date:
        return date(self.year, 1, 1)

    @property
    def period_end(self) -> date:
        return date(self.year, 12, 31)


def parse_bilant(raw: dict[str, Any]) -> RomanianAccounts | None:
    """The accounts in a ``bilant`` response, or ``None`` when ANAF has none for that year.

    Example:
        >>> parse_bilant({"an": 2024, "cui": 1, "deni": "", "caen": 0, "den_caen": "", "i": []}) is None
        True
    """
    indicators: dict[str, float] = {}
    for entry in raw.get("i") or []:
        code, value = str(entry.get("indicator", "")).upper(), entry.get("val_indicator")
        if re.fullmatch(r"I\d+", code) and isinstance(value, int | float):
            indicators[code] = float(value)
    if not indicators:
        return None
    return RomanianAccounts(
        cui=str(raw["cui"]),
        year=int(raw["an"]),
        name=str(raw.get("deni") or "").strip(),
        caen=str(raw.get("caen") or ""),
        activity=str(raw.get("den_caen") or "").strip(),
        indicators=indicators,
    )


class AnafClient:
    """Reads the key figures of Romanian annual accounts from ANAF's web service.

    Responses are cached on disk; recent years are fetched again after a month (accounts can be
    corrected), years not published yet after a week.

    Example:
        >>> AnafClient().accounts("160796", 2024).indicators["I13"]  # doctest: +SKIP
        27814242258.0
    """

    def __init__(self, cache: DiskCache | None = None, http: httpx.Client | None = None) -> None:
        self.cache = cache or DiskCache()
        self._http = http or httpx.Client(timeout=60, headers={"User-Agent": USER_AGENT})
        self._last_call = 0.0

    def _get(self, cui: str, year: int) -> dict[str, Any]:
        wait = _MIN_INTERVAL - (time.monotonic() - self._last_call)
        if wait > 0:
            time.sleep(wait)
        self._last_call = time.monotonic()
        try:
            resp = self._http.get(API, params={"an": year, "cui": cui})
            resp.raise_for_status()
            return dict(resp.json())
        except (httpx.HTTPError, ValueError) as exc:
            raise EurofinError(
                f"ANAF's financial statements service (webservicesp.anaf.ro) failed: {exc}"
            ) from exc

    def accounts(self, cui: str, year: int) -> RomanianAccounts | None:
        """The company's indicators for fiscal ``year``, or ``None`` if ANAF publishes none."""
        cui = normalise_cui(cui)
        key = f"ro1-{cui}-{year}"
        cached = self.cache.get(key)
        today = date.today()
        if cached is not None:
            age = (today - date.fromisoformat(cached["fetched"])).days
            recent = year >= today.year - 2
            empty = not cached["response"].get("i")
            if not ((empty and age > _EMPTY_REFRESH_DAYS) or (recent and age > _REFRESH_DAYS)):
                return parse_bilant(cached["response"])
        response = self._get(cui, year)
        self.cache.set(key, {"fetched": today.isoformat(), "response": response})
        return parse_bilant(response)

    def latest_year(self) -> int:
        """The most recent fiscal year that can have been filed (accounts are due by May-June)."""
        today = date.today()
        return today.year - 1 if today.month >= 5 else today.year - 2
