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

import io
import logging
import re
import time
from dataclasses import dataclass
from datetime import date
from typing import Any

import httpx
import pandas as pd

from eurofin import __version__
from eurofin.cache import DiskCache
from eurofin.exceptions import EurofinError

logger = logging.getLogger(__name__)

API = "https://webservicesp.anaf.ro/bilant"
NAMES_API = "https://webservicesp.anaf.ro/api/PlatitorTvaRest/v9/tva"
PORTAL_API = "https://data.gov.ro/api/3/action/package_search"
SOURCE = "https://data.gov.ro/dataset?q=situatii+financiare"
USER_AGENT = f"eurofin/{__version__} (+https://github.com/pm-alexandre/eurofin)"
FIRST_YEAR = 2019  # the web service serves fiscal years 2019 onwards
_MIN_INTERVAL = 1.05  # ANAF asks for at most one request per second
_WEIGHTS = (7, 5, 3, 2, 1, 7, 5, 3, 2)
_REFRESH_DAYS = 30  # recent years may be refiled or corrected
_EMPTY_REFRESH_DAYS = 7  # a year not published yet may be soon
# Yearly bulk files on data.gov.ro, one per kind of filer, with the same columns (CUI, CAEN,
# I1..I20): UU most companies, BL_BS_SL the larger ones, IR those reporting under IFRS. Banks,
# insurers, funds and non-profits file other forms (other files) and are not read.
_BULK = re.compile(r"^web_(uu|bl_bs_sl|ir)_an(\d{4})\.txt$", re.IGNORECASE)
_BULK_COLUMNS = ["CUI", "CAEN", *(f"I{n}" for n in range(1, 21))]
_NAMES_BATCH = 100  # CUIs per request to ANAF's identification service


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

    # -- Bulk files (every company of a year) ----------------------------------------------------

    def _bulk_urls(self, year: int) -> list[str]:
        """Download links of the year's bulk files (UU, BL_BS_SL, IR) on data.gov.ro."""
        try:
            resp = self._http.get(PORTAL_API, params={"q": f"situatii financiare {year}", "rows": 50})
            resp.raise_for_status()
            packages = resp.json()["result"]["results"]
        except (httpx.HTTPError, ValueError, KeyError) as exc:
            raise EurofinError(f"data.gov.ro, where ANAF publishes its bulk files, failed: {exc}") from exc
        found: dict[str, tuple[str, str]] = {}  # kind -> (modified, url): the latest publication wins
        for package in packages:
            for resource in package.get("resources") or []:
                match = _BULK.match(str(resource.get("name") or "").strip())
                if match is None or int(match.group(2)) != year:
                    continue
                kind, modified = (
                    match.group(1).lower(),
                    str(resource.get("last_modified") or resource.get("created") or ""),
                )
                if kind not in found or modified > found[kind][0]:
                    found[kind] = (modified, str(resource["url"]))
        if "uu" not in found or "bl_bs_sl" not in found:
            raise EurofinError(
                f"ANAF's bulk files for fiscal {year} are not on data.gov.ro (yet): they are usually "
                "published in the summer following the year."
            )
        return [url for _, url in found.values()]

    def bulk(self, year: int) -> pd.DataFrame:
        """Every company's indicators for fiscal ``year``: columns ``CUI``, ``CAEN``, ``I1``..``I20``.

        The year's files (about 90 MB) are downloaded once and cached compressed (about 25 MB);
        recent years are downloaded again after a month.

        Raises:
            EurofinError: The files cannot be downloaded or do not have the expected columns.
        """
        directory = self.cache.directory / "ro"
        path = directory / f"accounts-{year}.csv.gz"
        if path.exists():
            age = (date.today() - date.fromtimestamp(path.stat().st_mtime)).days
            if year < date.today().year - 2 or age <= _REFRESH_DAYS:
                return pd.read_csv(path, dtype={"CUI": "int64", "CAEN": "string"})
        frames = []
        for url in self._bulk_urls(year):
            logger.info("Downloading %s", url)
            try:
                with self._http.stream("GET", url, timeout=600) as resp:
                    resp.raise_for_status()
                    raw = b"".join(resp.iter_bytes())
            except httpx.HTTPError as exc:
                raise EurofinError(f"Downloading ANAF's bulk file {url} failed: {exc}") from exc
            frame = pd.read_csv(io.BytesIO(raw), dtype={"CAEN": "string"}, encoding="latin-1")
            frame.columns = [str(c).strip().upper() for c in frame.columns]
            if list(frame.columns) != _BULK_COLUMNS:
                raise EurofinError(f"ANAF's bulk file {url} has unexpected columns: {list(frame.columns)}")
            frames.append(frame)
        table = pd.concat(frames, ignore_index=True)
        table["CUI"] = pd.to_numeric(table["CUI"], errors="coerce")
        table = table.dropna(subset=["CUI"]).astype({"CUI": "int64"})
        table = table.drop_duplicates(subset="CUI", keep="last")
        directory.mkdir(parents=True, exist_ok=True)
        tmp = directory / f"accounts-{year}.tmp.gz"
        table.to_csv(tmp, index=False, compression="gzip")
        tmp.replace(path)
        return table

    def names(self, cuis: list[str]) -> dict[str, str]:
        """Registered names of companies, from ANAF's identification service (100 per request).

        Codes ANAF does not know, and natural persons (sole traders), are left out.
        """
        names: dict[str, str] = {}
        today = date.today().isoformat()
        for i in range(0, len(cuis), _NAMES_BATCH):
            batch = cuis[i : i + _NAMES_BATCH]
            wait = _MIN_INTERVAL - (time.monotonic() - self._last_call)
            if wait > 0:
                time.sleep(wait)
            self._last_call = time.monotonic()
            try:
                resp = self._http.post(NAMES_API, json=[{"cui": int(c), "data": today} for c in batch])
                resp.raise_for_status()
                found = resp.json().get("found") or []
            except (httpx.HTTPError, ValueError) as exc:
                logger.warning("ANAF's identification service failed (%s): companies shown by CUI", exc)
                continue
            for entry in found:
                general = entry.get("date_generale") or {}
                if "FIZIC" in str(general.get("forma_organizare") or "").upper():
                    continue  # a natural person (sole trader): never shown by name
                if general.get("cui") and general.get("denumire"):
                    names[str(general["cui"])] = str(general["denumire"]).strip()
        return names
