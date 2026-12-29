"""Client for the annual report figures of Estonian companies (e-Business Register, open data).

The Estonian e-Business Register (Registrite ja Infosüsteemide Keskus, RIK) publishes as open
data (CC BY 4.0, no account) three kinds of bulk files used here:

- the general data of every annual report filed since 2019 (one row per report: registry code,
  fiscal year, period, whether it is consolidated...);
- per fiscal year, the key elements of every report (about 20: revenue, staff costs,
  depreciation, operating profit, profit before tax, net profit, assets, equity, liabilities,
  headcount), for the company and, in group reports, for the group;
- the register's simple data (name, legal form, status), to find a company by name.

Each file is downloaded once (20 to 25 MB, zipped), reduced to the columns eurofin needs and
kept in the cache as NumPy arrays; it is refreshed when it is more than 30 days old. A company's
figures are then read from the cache in a fraction of a second.
"""

from __future__ import annotations

import io
import json
import logging
import re
import time
import zipfile
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any, Literal

import httpx
import numpy as np
import pandas as pd

from eurofin import __version__
from eurofin.cache import DiskCache
from eurofin.exceptions import CompanyNotFound, EurofinError

logger = logging.getLogger(__name__)

BASE_URL = "https://avaandmed.ariregister.rik.ee"
LISTING = f"{BASE_URL}/en/downloading-open-data"
REGISTER_FILE = "/sites/default/files/avaandmed/ettevotja_rekvisiidid__lihtandmed.csv.zip"
DATASET = LISTING
LICENCE = "CC BY 4.0, Estonian e-Business Register (RIK) open data"
USER_AGENT = f"eurofin/{__version__} (+https://github.com/pm-alexandre/eurofin)"
REFRESH_DAYS = 30
_GENERAL = re.compile(r'href="(/sites/default/files/1\.aruannete_yldandmed[^"]*?\.zip)"')
_ACTIVITIES = re.compile(r'href="(/sites/default/files/2\.EMTAK_[^"]*?\.zip)"')
_COUNTRIES = re.compile(r'href="(/sites/default/files/3\.[^"]*?geograafili[^"]*?\.zip)"')
_ELEMENTS = re.compile(r'href="(/sites/default/files/4\.(\d{4})_aruannete_elemendid[^"]*?\.zip)"')
_DOWNLOAD_ATTEMPTS = 8  # the server cuts long downloads: carry on from where it stopped
_CODE = re.compile(r"^\d{8}$")
# Sole traders are natural persons: never listed by name search.
_PERSON_FORMS = {"Füüsilisest isikust ettevõtja"}
# A statement's own table comes before the cash flow statement and notes that repeat an element.
_TABLE_ORDER = ("bilanss", "kasumiaruanne", "tulemiaruanne", "tööjõukulud", "rahavoogude", "pdf")


def normalise_code(value: str) -> str:
    """Return an Estonian registry code (8 digits), or raise ``ValueError``.

    Example:
        >>> normalise_code("EE 1023 8429"), normalise_code("10238429")
        ('10238429', '10238429')
    """
    compact = re.sub(r"[\s.\-/]", "", value).upper().removeprefix("EE")
    if not _CODE.match(compact):
        raise ValueError(f"{value!r} is not an Estonian registry code (8 digits, e.g. 10238429)")
    return compact


@dataclass(frozen=True)
class EstonianReport:
    """The general data of one annual report."""

    id: int  # report id whose elements are published (the completed report, if any)
    code: str
    year: int  # fiscal year as the register gives it ("aruandeaasta")
    consolidated: bool  # the report includes consolidated (group) statements
    period_start: date | None
    period_end: date
    submitted: date | None
    legal_form: str
    filed_id: int | None = None  # the report as first filed, when ``id`` is its completed version

    @property
    def fiscal_year(self) -> int:
        """Calendar year of the closing date (January and February closings: the year before)."""
        return self.period_end.year - 1 if self.period_end.month <= 2 else self.period_end.year


def _dmy(text: Any) -> date | None:
    if not isinstance(text, str) or not re.match(r"^\d{2}\.\d{2}\.\d{4}$", text):
        return None
    day, month, year = text.split(".")
    return date(int(year), int(month), int(day))


def _table_rank(table: str) -> int:
    lowered = table.lower()
    return next((i for i, key in enumerate(_TABLE_ORDER) if key in lowered), len(_TABLE_ORDER))


def _read_zipped_csv(data: bytes, **kwargs: Any) -> pd.DataFrame:
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        name = next(n for n in archive.namelist() if n.lower().endswith(".csv"))
        with archive.open(name) as fh:
            frame: pd.DataFrame = pd.read_csv(fh, sep=";", **kwargs)
            return frame


def reduce_general(frame: pd.DataFrame) -> dict[str, np.ndarray]:
    """Arrays of the report general data, sorted by registry code."""
    report = pd.to_numeric(frame["report_id"], errors="coerce")
    completed = pd.to_numeric(frame["taidetud_aruanne_report_id"], errors="coerce")
    code = pd.to_numeric(frame["registrikood"], errors="coerce")
    keep = report.notna() & code.notna()
    frame, report, completed, code = frame[keep], report[keep], completed[keep], code[keep]
    order = np.argsort(code.to_numpy(dtype=np.int64), kind="stable")

    def text(column: str) -> np.ndarray:
        return frame[column].fillna("").astype(str).to_numpy(dtype=str)[order]

    return {
        "code": code.to_numpy(dtype=np.int64)[order],
        "report": report.to_numpy(dtype=np.int64)[order],
        "completed": completed.fillna(-1).to_numpy(dtype=np.int64)[order],
        "year": pd.to_numeric(frame["aruandeaasta"], errors="coerce")
        .fillna(0)
        .to_numpy(dtype=np.int32)[order],
        "consolidated": (frame["kas konsolideeritud?"].astype(str) == "Jah").to_numpy()[order],
        "start": text("period_start"),
        "end": text("period_end"),
        "submitted": text("esitatud_kpv"),
        "form": text("õiguslik vorm"),
    }


def reduce_elements(frame: pd.DataFrame) -> dict[str, np.ndarray]:
    """Arrays of one year's report elements, sorted by report id.

    Elements are named by their XBRL name (``Revenue``); the few figures of reports filed as PDF
    (IFRS filers) have no name and are named ``pdf:<label>`` (``pdf:Müügitulu``).
    """
    values = pd.to_numeric(frame["vaartus"], errors="coerce")
    names = frame["elemendi_nimetus"].astype("string")
    pdf = "pdf:" + frame["elemendi_label"].astype("string")
    element = names.where(names.notna() & (names != ""), pdf)
    keep = values.notna() & element.notna()
    frame, values, element = frame[keep], values[keep], element[keep]
    elements, element_idx = np.unique(element.to_numpy(dtype=str), return_inverse=True)
    tables, table_idx = np.unique(frame["tabel"].astype(str).to_numpy(dtype=str), return_inverse=True)
    report = frame["report_id"].to_numpy(dtype=np.int64)
    order = np.lexsort((np.array([_table_rank(t) for t in tables])[table_idx], report))
    return {
        "report": report[order],
        "element": element_idx.astype(np.int32)[order],
        "table": table_idx.astype(np.int32)[order],
        "value": values.to_numpy(dtype=np.float64)[order],
        "elements": elements,
        "tables": tables,
    }


def reduce_activities(frame: pd.DataFrame) -> dict[str, np.ndarray]:
    """Arrays of the sales by activity (EMTAK code), sorted by report id."""
    values = pd.to_numeric(frame["Jaotatud müügitulu"], errors="coerce")
    frame, values = frame[values.notna()], values[values.notna()]
    report = frame["report_id"].to_numpy(dtype=np.int64)
    order = np.argsort(report, kind="stable")
    return {
        "report": report[order],
        "label": frame["emtak"].astype(str).to_numpy(dtype=str)[order],
        "value": values.to_numpy(dtype=np.float64)[order],
        "main": (frame["põhitegevusala"].astype(str) == "jah").to_numpy()[order],
        "version": frame["emtak_version"].astype(str).to_numpy(dtype=str)[order],
    }


def reduce_countries(frame: pd.DataFrame) -> dict[str, np.ndarray]:
    """Arrays of the sales by country (names as the register writes them), sorted by report id."""
    values = pd.to_numeric(frame["Müügitulu geograafiliste piirkondade lõikes"], errors="coerce")
    frame, values = frame[values.notna()], values[values.notna()]
    report = frame["report_id"].to_numpy(dtype=np.int64)
    order = np.argsort(report, kind="stable")
    return {
        "report": report[order],
        "label": frame["Riigi nimetus"].astype(str).to_numpy(dtype=str)[order],
        "value": values.to_numpy(dtype=np.float64)[order],
    }


def reduce_register(frame: pd.DataFrame) -> pd.DataFrame:
    """Name, legal form, status and first entry date of every registered entity."""
    out = pd.DataFrame(
        {
            "code": frame["ariregistri_kood"].astype(str).str.zfill(8),
            "name": frame["nimi"].astype(str),
            "form": frame["ettevotja_oiguslik_vorm"].fillna("").astype(str),
            "status": frame["ettevotja_staatus_tekstina"].fillna("").astype(str),
            "registered": frame["ettevotja_esmakande_kpv"].fillna("").astype(str),
        }
    )
    return out[~out["form"].isin(_PERSON_FORMS)].reset_index(drop=True)


class AriregisterClient:
    """Reads the Estonian annual report figures and register from the bulk open data files.

    Example:
        >>> client = AriregisterClient()  # doctest: +SKIP
        >>> [r.fiscal_year for r in client.reports("10238429")]  # doctest: +SKIP
        [2019, 2020, 2021, 2022, 2023, 2024, 2025]
    """

    def __init__(self, cache: DiskCache | None = None, http: httpx.Client | None = None) -> None:
        self.cache = cache or DiskCache()
        self._http = http or httpx.Client(
            base_url=BASE_URL, timeout=300, follow_redirects=True, headers={"User-Agent": USER_AGENT}
        )
        self._links: dict[str, str] | None = None
        self._loaded: dict[str, Any] = {}

    @property
    def directory(self) -> Path:
        return self.cache.directory / "ee"

    # -- downloads -------------------------------------------------------------------------

    def _get(self, path: str) -> bytes:
        data = bytearray()
        for attempt in range(1, _DOWNLOAD_ATTEMPTS + 1):
            before = len(data)
            headers = {"Accept-Encoding": "identity"}  # so that a resumed download counts file bytes
            if before:
                headers["Range"] = f"bytes={before}-"
            try:
                with self._http.stream("GET", path, headers=headers) as resp:
                    resp.raise_for_status()
                    if before and resp.status_code != 206:  # the whole file again
                        data.clear()
                    for chunk in resp.iter_bytes():
                        data += chunk
                return bytes(data)
            except httpx.HTTPError as exc:
                stuck = isinstance(exc, httpx.HTTPStatusError) or len(data) <= before
                if stuck or attempt == _DOWNLOAD_ATTEMPTS:
                    raise EurofinError(
                        f"The Estonian e-Business Register open data ({BASE_URL}) is unreachable: {exc}"
                    ) from exc
                logger.info("Download cut after %.1f MB, resuming…", len(data) / 1e6)
        raise AssertionError("unreachable")

    def links(self) -> dict[str, str]:
        """Current links of the bulk files: ``general``, ``register`` and ``elements-<year>``."""
        if self._links is None:
            page = self._get(LISTING).decode("utf-8", "replace")
            general = _GENERAL.search(page)
            if general is None:
                raise EurofinError(f"No annual report files found on {LISTING}: the page has changed.")
            links = {"general": general.group(1), "register": REGISTER_FILE}
            for name, pattern in (("activities", _ACTIVITIES), ("countries", _COUNTRIES)):
                if found := pattern.search(page):
                    links[name] = found.group(1)
            for match in _ELEMENTS.finditer(page):
                links[f"elements-{match.group(2)}"] = match.group(1)
            self._links = links
        return self._links

    def _meta_path(self, name: str) -> Path:
        return self.directory / f"{name}.json"

    def _fresh(self, name: str) -> bool:
        try:
            meta = json.loads(self._meta_path(name).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return False
        return bool(time.time() - float(meta.get("fetched", 0)) < REFRESH_DAYS * 86400)

    def _store(self, name: str, arrays: dict[str, np.ndarray], source: str) -> None:
        self.directory.mkdir(parents=True, exist_ok=True)
        tmp = self.directory / f"{name}.tmp.npz"
        np.savez_compressed(tmp, **arrays)  # type: ignore[arg-type]
        tmp.replace(self.directory / f"{name}.npz")
        self._meta_path(name).write_text(
            json.dumps({"fetched": time.time(), "source": source}), encoding="utf-8"
        )

    def _arrays(self, name: str) -> dict[str, np.ndarray] | None:
        if name in self._loaded:
            return dict(self._loaded[name])
        path = self.directory / f"{name}.npz"
        if not path.exists() or not self._fresh(name):
            link = self.links().get(name)
            if link is None:
                return None
            logger.info("Downloading %s (Estonian e-Business Register open data)…", link.rsplit("/", 1)[-1])
            data = self._get(link)
            if name == "general":
                frame = _read_zipped_csv(data, dtype=str)
                arrays = reduce_general(frame)
            elif name in ("activities", "countries"):
                frame = _read_zipped_csv(data, dtype=str, encoding="utf-8-sig", keep_default_na=False)
                arrays = reduce_activities(frame) if name == "activities" else reduce_countries(frame)
            else:
                frame = _read_zipped_csv(
                    data, usecols=["report_id", "tabel", "elemendi_label", "elemendi_nimetus", "vaartus"]
                )
                arrays = reduce_elements(frame)
            self._store(name, arrays, link)
        with np.load(path, allow_pickle=False) as loaded:
            arrays = {key: loaded[key] for key in loaded.files}
        self._loaded[name] = arrays
        return arrays

    def has_register(self) -> bool:
        """Whether the register (names, for search) is cached and fresh: searching needs no download."""
        return (self.directory / "register.csv.gz").exists() and self._fresh("register")

    def _register(self) -> pd.DataFrame:
        if "register" in self._loaded:
            frame: pd.DataFrame = self._loaded["register"]
            return frame
        path = self.directory / "register.csv.gz"
        if not path.exists() or not self._fresh("register"):
            logger.info("Downloading the Estonian register (names of companies)…")
            data = self._get(self.links()["register"])
            frame = reduce_register(_read_zipped_csv(data, dtype=str, encoding="utf-8-sig"))
            self.directory.mkdir(parents=True, exist_ok=True)
            frame.to_csv(path, index=False, compression="gzip")
            self._meta_path("register").write_text(
                json.dumps({"fetched": time.time(), "source": REGISTER_FILE}), encoding="utf-8"
            )
        frame = pd.read_csv(path, dtype=str, keep_default_na=False)
        self._loaded["register"] = frame
        return frame

    # -- queries ---------------------------------------------------------------------------

    def company(self, code: str) -> dict[str, str] | None:
        """The register's record of a company (name, legal form, status), or ``None``."""
        code = normalise_code(code)
        register = self._register()
        rows = register[register["code"] == code]
        return None if rows.empty else {str(k): str(v) for k, v in rows.iloc[0].items()}

    def search(self, name: str, *, limit: int = 10) -> list[dict[str, str]]:
        """Find Estonian companies whose name contains every word of ``name`` (sole traders excluded).

        Returns:
            Dicts with ``code``, ``name``, ``form``, ``status`` and ``registered``; registered
            companies first, then the shortest names.

        Example:
            >>> AriregisterClient().search("tallink grupp")[0]["code"]  # doctest: +SKIP
            '10238429'
        """
        words = [w for w in re.split(r"\W+", name.casefold()) if w]
        if not words:
            return []
        register = self._register()
        folded = register["name"].str.casefold()
        mask = pd.Series(True, index=register.index)
        for word in words:
            mask &= folded.str.contains(word, regex=False)
        hits = register[mask].copy()
        hits["_inactive"] = hits["status"] != "Registrisse kantud"
        whole = hits["name"].str.casefold()
        for word in words:  # "tallink" finds Tallink Grupp before Metallink
            whole = whole.str.replace(rf"\b{re.escape(word)}\b", "\0", regex=True)
        hits["_partial"] = ~whole.str.count("\0").ge(len(words))
        hits["_length"] = hits["name"].str.len()
        hits = hits.sort_values(["_inactive", "_partial", "_length", "name"]).head(limit)
        return [
            {k: str(row[k]) for k in ("code", "name", "form", "status", "registered")}
            for _, row in hits.iterrows()
        ]

    def reports(self, code: str) -> list[EstonianReport]:
        """Every annual report of a company in the open data (from 2019), oldest first.

        Raises:
            CompanyNotFound: The company has filed no annual report in the open data.
        """
        code = normalise_code(code)
        general = self._arrays("general")
        assert general is not None  # the general file always exists
        lo, hi = np.searchsorted(general["code"], [int(code), int(code) + 1])
        reports = []
        for i in range(int(lo), int(hi)):
            end = _dmy(str(general["end"][i]))
            if end is None:
                continue
            completed = int(general["completed"][i])
            reports.append(
                EstonianReport(
                    id=completed if completed > 0 else int(general["report"][i]),
                    code=code,
                    year=int(general["year"][i]),
                    consolidated=bool(general["consolidated"][i]),
                    period_start=_dmy(str(general["start"][i])),
                    period_end=end,
                    submitted=_dmy(str(general["submitted"][i])),
                    legal_form=str(general["form"][i]),
                    filed_id=int(general["report"][i]) if completed > 0 else None,
                )
            )
        if not reports:
            raise CompanyNotFound(
                code, source="the Estonian e-Business Register's annual reports", identifier="registry code"
            )
        return sorted(reports, key=lambda r: (r.period_end, r.id))

    def elements(self, report: EstonianReport) -> dict[str, tuple[float, str]]:
        """A report's elements: ``{element: (value, table)}``, the statement's own table first.

        A completed report's elements are published under its id, the first filing's otherwise.
        """
        arrays = self._arrays(f"elements-{report.year}")
        if arrays is None:
            return {}
        found: dict[str, tuple[float, str]] = {}
        for report_id in (report.id, report.filed_id):
            if report_id is None:
                continue
            lo, hi = np.searchsorted(arrays["report"], [report_id, report_id + 1])
            for i in range(int(lo), int(hi)):
                name = str(arrays["elements"][arrays["element"][i]])
                if name not in found:
                    found[name] = (float(arrays["value"][i]), str(arrays["tables"][arrays["table"][i]]))
            if found:
                break
        return found

    def sales(self, report: EstonianReport, by: Literal["activities", "countries"]) -> list[dict[str, Any]]:
        """A report's sales split by activity or by country, as published.

        Returns:
            Dicts with ``label`` (EMTAK code or country name) and ``value``; also ``main`` and
            ``version`` (of the classification) for activities.

        Raises:
            EurofinError: The register no longer lists the file.
        """
        arrays = self._arrays(by)
        if arrays is None:
            raise EurofinError(f"No file of sales by {by} found on {LISTING}: the page has changed.")
        for report_id in (report.id, report.filed_id):
            if report_id is None:
                continue
            lo, hi = np.searchsorted(arrays["report"], [report_id, report_id + 1])
            if hi > lo:
                keys = [k for k in arrays if k != "report"]
                return [{k: arrays[k][i].item() for k in keys} for i in range(int(lo), int(hi))]
        return []

    def years(self) -> list[int]:
        """Fiscal years for which the register publishes report elements."""
        return sorted(int(k.split("-", 1)[1]) for k in self.links() if k.startswith("elements-"))
