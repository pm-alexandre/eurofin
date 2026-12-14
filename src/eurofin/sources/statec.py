"""Luxembourg annual accounts, from the open data of the Central Balance Sheet Office (STATEC).

Luxembourg companies file their annual accounts through the eCDF platform; the Centrale des
Bilans, run by STATEC, publishes the public part of every filing as open data on data.public.lu
(CC BY 4.0, no account): balance sheets and, unless the company kept it confidential, profit and
loss accounts, with one value per line of the standard eCDF forms (full and abbreviated models)
and the previous year's figures next to each value.

eurofin reads the "high-value dataset" files: one file per year of filing (``annualdeposits2025``
holds the accounts of fiscal years starting in 2024, filed in 2025), about 200-250 MB each.
A file is downloaded once, reduced to compact NumPy arrays (about 20 MB) and kept in the cache;
the raw file is never stored. The file of the current year is refreshed after 30 days, older ones
after a year. Filings later replaced by a correction are dropped using STATEC's list of cancelled
filings. Accounts filed late (after the year following the fiscal year) are not in these files.

Source: STATEC - Centrale des bilans (CC BY 4.0).
"""

from __future__ import annotations

import json
import logging
import re
import tempfile
import time
import xml.etree.ElementTree as ET
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

import httpx
import numpy as np

from eurofin import __version__
from eurofin.cache import DiskCache
from eurofin.exceptions import EurofinError

logger = logging.getLogger(__name__)

PORTAL = "https://data.public.lu"
DATASET = PORTAL + "/api/1/datasets/hvd-annex-5-companies-and-company-ownership-annual-deposits-{year}/"
CANCELLED = PORTAL + "/api/1/datasets/depots-annules/"
SOURCE = "STATEC - Centrale des bilans (data.public.lu, CC BY 4.0)"
USER_AGENT = f"eurofin/{__version__} (+https://github.com/pm-alexandre/eurofin)"
FIRST_YEAR = 2013  # first file of filings (accounts of fiscal 2012)
_REFRESH_DAYS = 30
_REFRESH_OLD_DAYS = 365

BALANCE_TYPES = ("CA_BILAN", "CA_BILANABR", "CA_BILANSOPRAFI")
PL_TYPES = ("CA_COMPP", "CA_COMPPABR", "CA_COMPPSOPARFI")
TYPES = BALANCE_TYPES + PL_TYPES

_HEAD = re.compile(r"\{ RcsNumber : (.*?), LegalUnitName : (.*?), Declarations : \[")
_DECL = re.compile(
    r"\{ Declaration : \{ language : \w+, model : (\w+), type : (\w+), StartDate : ([\d-]+), "
    r"EndDate : ([\d-]+), YearRef : \d+, RCSDepositDate : ([\dTZ:.-]+), ID_Doc : (\d+), "
    r"Currency : (\w+), FormData : "
)
_NUMBER = r"-?\d+(?:\.\d+)?|\{[^}]*\}"  # a value, or { xsi:nil : true ... } when left empty
_FIELD = re.compile(rf"\bid : (\w+), Label : [^{{}}\[\]]*?, Data : ({_NUMBER}), PreviousData : ({_NUMBER})")
_PREFIX = '"Declarations" : '


def normalise_rcs(value: str) -> str:
    """Luxembourg Trade and Companies Register number: a letter and digits (``B10807``).

    Spaces and dots may stay. Numbers starting with A (sole traders, named after a person) are
    refused.

    Example:
        >>> normalise_rcs("b 10.807"), normalise_rcs("LU B10807")
        ('B10807', 'B10807')
    """
    text = re.sub(r"[\s.]", "", value.strip().upper())
    if text.startswith("LU") and len(text) > 2 and text[2].isalpha():
        text = text[2:]
    if not re.fullmatch(r"[A-Z]\d{1,6}", text):
        raise ValueError(f"{value!r} is not a Luxembourg RCS number: a letter and up to 6 digits (B10807).")
    if text.startswith("A"):
        raise ValueError(
            f"{value!r} is a sole trader's number (A...): eurofin does not look up natural persons."
        )
    return text


@dataclass(frozen=True)
class Declaration:
    """One form filed: a balance sheet or a profit and loss account."""

    rcs: str
    doc: int  # STATEC's ID_Doc, unique per form
    type: str  # CA_BILAN, CA_BILANABR, CA_COMPP, CA_COMPPABR...
    model: str
    start: date
    end: date
    deposited: str  # ISO date-time of the filing
    currency: str
    data: dict[str, float]  # line id -> value of the fiscal year
    previous: dict[str, float]  # line id -> value of the previous fiscal year, as filed


def parse_hvd(lines: Iterable[str]) -> dict[str, np.ndarray]:
    """Reduce a high-value dataset file (iterated line by line) to compact arrays.

    Each entry of the file holds one company's forms as a text whose values are not quoted;
    only the RCS number, name, form headers and line values are kept (never the labels).

    Example:
        >>> line = (
        ...     '"Declarations" : "{ RcsNumber : B1, LegalUnitName : X, Declarations : [ '
        ...     "{ Declaration : { language : FR, model : 1, type : CA_BILANABR, StartDate : 2024-01-01, "
        ...     "EndDate : 2024-12-31, YearRef : 2024, RCSDepositDate : 2025-06-16T09:13:23Z, ID_Doc : 7, "
        ...     "Currency : EUR, FormData : { Field : { id : 0_Actif_2010, Label : TOTAL, Data : 5.00, "
        ...     'PreviousData : 4.00 } } } } ] }"'
        ... )
        >>> arrays = parse_hvd([line])
        >>> codes = arrays["code"][arrays["field_code"]]
        >>> arrays["company_name"].tolist(), codes.tolist(), arrays["field_data"].tolist()
        (['X'], ['0_Actif_2010'], [5.0])
    """
    company_rcs: list[str] = []
    company_name: list[str] = []
    decl: dict[str, list[Any]] = {
        k: [] for k in ("rcs", "doc", "type", "model", "start", "end", "deposit", "cur")
    }
    field_decl: list[int] = []
    field_code: list[int] = []
    field_data: list[float] = []
    field_prev: list[float] = []
    codes: dict[str, int] = {}
    for line in lines:
        text = line.strip()
        if not text.startswith(_PREFIX):
            continue
        try:
            body = json.loads(text[len(_PREFIX) :].rstrip(","))
        except ValueError:
            logger.warning("Skipping an unreadable entry of the Luxembourg open data")
            continue
        head = _HEAD.match(body)
        if head is None:
            continue
        rcs, name = head.group(1).strip(), head.group(2).strip()
        if rcs.startswith("A"):  # sole traders: named after a person
            continue
        company_rcs.append(rcs)
        company_name.append(name)
        parts = _DECL.split(body)
        for i in range(1, len(parts) - 7, 8):
            model, kind, start, end, deposit, doc, currency = parts[i : i + 7]
            if kind not in TYPES:
                continue
            index = len(decl["doc"])
            for key, value in zip(
                ("rcs", "doc", "type", "model", "start", "end", "deposit", "cur"),
                (rcs, int(doc), TYPES.index(kind), model, start, end, deposit, currency),
                strict=True,
            ):
                decl[key].append(value)
            for line_id, value, previous in _FIELD.findall(parts[i + 7]):
                current, prior = _number(value), _number(previous)
                if current is None and prior is None:
                    continue
                field_decl.append(index)
                field_code.append(codes.setdefault(line_id, len(codes)))
                field_data.append(np.nan if current is None else current)
                field_prev.append(np.nan if prior is None else prior)
    return {
        "company_rcs": np.array(company_rcs, dtype=str),
        "company_name": np.array(company_name, dtype=str),
        "decl_rcs": np.array(decl["rcs"], dtype=str),
        "decl_doc": np.array(decl["doc"], dtype=np.int64),
        "decl_type": np.array(decl["type"], dtype=np.int8),
        "decl_model": np.array(decl["model"], dtype=str),
        "decl_start": np.array(decl["start"], dtype=str),
        "decl_end": np.array(decl["end"], dtype=str),
        "decl_deposit": np.array(decl["deposit"], dtype=str),
        "decl_currency": np.array(decl["cur"], dtype=str),
        "field_decl": np.array(field_decl, dtype=np.int32),
        "field_code": np.array(field_code, dtype=np.int16),
        "field_data": np.array(field_data, dtype=np.float64),
        "field_prev": np.array(field_prev, dtype=np.float64),
        "code": np.array(list(codes), dtype=str),
    }


def _number(text: str) -> float | None:
    return None if text.startswith("{") else float(text)


def parse_cancelled(content: bytes) -> np.ndarray:
    """ID_Doc of the filings replaced by a correction (STATEC's cancellation file).

    Example:
        >>> parse_cancelled(b"<D><CancellationDeclaration><ID_Doc>12</ID_Doc></CancellationDeclaration></D>")
        array([12])
    """
    root = ET.fromstring(content)
    docs = [int(el.text) for el in root.iter("ID_Doc") if el.text and el.text.strip().isdigit()]
    return np.array(sorted(docs), dtype=np.int64)


class StatecClient:
    """Client of the Luxembourg annual-accounts open data (cached, reduced to NumPy arrays).

    Example:
        >>> client = StatecClient()  # doctest: +SKIP
        >>> client.declarations("B10807", [2025])[0].data["8_ResultEx_2020"]  # doctest: +SKIP
        12704078.0
    """

    def __init__(self, cache: DiskCache | None = None, http: httpx.Client | None = None) -> None:
        self.cache = cache or DiskCache()
        self._http = http or httpx.Client(
            timeout=httpx.Timeout(60, read=300), follow_redirects=True, headers={"User-Agent": USER_AGENT}
        )
        self._loaded: dict[str, dict[str, np.ndarray]] = {}
        self._files: dict[int, str] | None = None

    @property
    def directory(self) -> Path:
        return self.cache.directory / "lu"

    # -- files ------------------------------------------------------------------------------

    def _json(self, url: str) -> dict[str, Any] | None:
        try:
            resp = self._http.get(url)
        except httpx.HTTPError as exc:
            raise EurofinError(f"data.public.lu is unreachable: {exc}") from exc
        if resp.status_code == 404:
            return None
        if resp.status_code >= 400:
            raise EurofinError(f"data.public.lu answered {resp.status_code} for {url}.")
        result: dict[str, Any] = resp.json()
        return result

    def latest_year(self) -> int:
        """The most recent year of filing published (the file of fiscal years starting the year before)."""
        files = self.files()
        if not files:
            raise EurofinError("No Luxembourg annual accounts file found on data.public.lu.")
        return max(files)

    def files(self) -> dict[int, str]:
        """Download link of each published year of filing (looked up once, then cached a week)."""
        if self._files is not None:
            return self._files
        cached = self.cache.get("lu-files")
        if cached is not None and time.time() - float(cached.get("fetched", 0)) < 7 * 86400:
            self._files = {int(k): str(v) for k, v in cached["files"].items()}
            return self._files
        files: dict[int, str] = {}
        year = date.today().year + 1
        misses = 0
        while year >= FIRST_YEAR and misses < 3:
            meta = self._json(DATASET.format(year=year))
            if meta is None:
                misses += 1 if not files else 3  # a gap after the newest file ends the list
            else:
                misses = 0
                urls = [
                    r["url"] for r in meta.get("resources", []) if str(r.get("url", "")).endswith(".json")
                ]
                if urls:
                    files[year] = urls[0]
            year -= 1
        self.cache.set("lu-files", {"fetched": time.time(), "files": {str(k): v for k, v in files.items()}})
        self._files = files
        return files

    def has_data(self) -> bool:
        """Whether at least one year of filings is cached: searching then needs no download."""
        return any(self.directory.glob("filings-*.npz"))

    def cached_years(self) -> list[int]:
        """Years of filing already in the cache (read without downloading)."""
        found = []
        for path in self.directory.glob("filings-*.npz"):
            year = path.stem.removeprefix("filings-")
            if year.isdigit():
                found.append(int(year))
        return sorted(found)

    def _fresh(self, name: str, days: int) -> bool:
        try:
            meta = json.loads((self.directory / f"{name}.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return False
        return bool(time.time() - float(meta.get("fetched", 0)) < days * 86400)

    def _store(self, name: str, arrays: dict[str, np.ndarray], source: str) -> None:
        self.directory.mkdir(parents=True, exist_ok=True)
        tmp = self.directory / f"{name}.tmp.npz"
        np.savez_compressed(tmp, **arrays)  # type: ignore[arg-type]
        tmp.replace(self.directory / f"{name}.npz")
        (self.directory / f"{name}.json").write_text(
            json.dumps({"fetched": time.time(), "source": source}), encoding="utf-8"
        )

    def _read(self, name: str) -> dict[str, np.ndarray] | None:
        path = self.directory / f"{name}.npz"
        if not path.exists():
            return None
        with np.load(path, allow_pickle=False) as loaded:
            return {key: loaded[key] for key in loaded.files}

    def year(self, year: int) -> dict[str, np.ndarray] | None:
        """The filings of one year of filing (downloaded once, about 200-250 MB), or None if unpublished."""
        name = f"filings-{year}"
        if name in self._loaded:
            return self._loaded[name]
        days = _REFRESH_DAYS if year >= date.today().year - 1 else _REFRESH_OLD_DAYS
        arrays = self._read(name) if self._fresh(name, days) else None
        if arrays is None:
            link = self.files().get(year)
            if link is None:
                return None
            logger.warning(
                "Downloading the Luxembourg annual accounts filed in %d (STATEC open data, about 250 MB, "
                "once; kept in the cache as about 20 MB)…",
                year,
            )
            arrays = parse_hvd(self._stream_lines(link))
            self._store(name, arrays, link)
        self._loaded[name] = arrays
        return arrays

    def _stream_lines(self, url: str) -> Iterator[str]:
        """Lines of a large file, downloaded to a temporary file that is deleted afterwards."""
        self.directory.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryFile(dir=self.directory) as tmp:
            try:
                with self._http.stream("GET", url) as resp:
                    resp.raise_for_status()
                    for chunk in resp.iter_bytes(1 << 20):
                        tmp.write(chunk)
            except httpx.HTTPError as exc:
                raise EurofinError(f"Could not download {url}: {exc}") from exc
            tmp.seek(0)
            for raw in tmp:
                yield raw.decode("utf-8", errors="replace")

    def cancelled(self) -> np.ndarray:
        """ID_Doc of every filing replaced by a correction (refreshed monthly, about 5 MB)."""
        name = "cancelled"
        if name in self._loaded:
            return self._loaded[name]["doc"]
        arrays = self._read(name) if self._fresh(name, _REFRESH_DAYS) else None
        if arrays is None:
            meta = self._json(CANCELLED)
            resources = sorted((meta or {}).get("resources", []), key=lambda r: str(r.get("title", "")))
            urls = [r["url"] for r in resources if str(r.get("url", "")).endswith(".xml")]
            if not urls:
                raise EurofinError("STATEC's list of cancelled filings was not found on data.public.lu.")
            try:
                resp = self._http.get(urls[-1])
                resp.raise_for_status()
            except httpx.HTTPError as exc:
                raise EurofinError(f"Could not download {urls[-1]}: {exc}") from exc
            arrays = {"doc": parse_cancelled(resp.content)}
            self._store(name, arrays, urls[-1])
        self._loaded[name] = arrays
        return arrays["doc"]

    # -- queries ----------------------------------------------------------------------------

    def declarations(self, rcs: str, years: Iterable[int]) -> list[Declaration]:
        """A company's forms in the given years of filing, cancelled ones dropped."""
        cancelled = self.cancelled()
        found = []
        for year in years:
            arrays = self.year(year)
            if arrays is None:
                continue
            for index in np.flatnonzero(arrays["decl_rcs"] == rcs):
                doc = int(arrays["decl_doc"][index])
                if np.isin(doc, cancelled):
                    continue
                found.append(_declaration(arrays, int(index), rcs, doc))
        return found

    def name(self, rcs: str, years: Iterable[int]) -> str | None:
        """The company's name in the most recent of the given years of filing."""
        for year in sorted(years, reverse=True):
            arrays = self.year(year)
            if arrays is not None:
                hits = np.flatnonzero(arrays["company_rcs"] == rcs)
                if hits.size:
                    return str(arrays["company_name"][hits[-1]])
        return None

    def search(self, name: str, *, limit: int = 10) -> list[dict[str, str]]:
        """Companies whose name contains ``name`` (the latest year of filing; downloaded if needed).

        Returns:
            Dicts with ``number`` (RCS) and ``name``.
        """
        arrays = self.year(self.latest_year())
        if arrays is None:
            return []
        wanted = _fold(name)
        names = arrays["company_name"]
        folded = np.char.lower(names.astype(str))
        hits = np.flatnonzero(np.char.find(folded, wanted) >= 0)
        seen: dict[str, str] = {}
        for index in hits:
            seen.setdefault(str(arrays["company_rcs"][index]), str(names[index]))
        ranked = sorted(seen.items(), key=lambda kv: (not _fold(kv[1]).startswith(wanted), len(kv[1])))
        return [{"number": rcs, "name": label} for rcs, label in ranked[:limit]]


def _fold(text: str) -> str:
    return text.strip().lower()


def _declaration(arrays: dict[str, np.ndarray], index: int, rcs: str, doc: int) -> Declaration:
    lo, hi = np.searchsorted(arrays["field_decl"], [index, index + 1])
    codes = arrays["code"][arrays["field_code"][lo:hi]]
    data = arrays["field_data"][lo:hi]
    prev = arrays["field_prev"][lo:hi]
    return Declaration(
        rcs=rcs,
        doc=doc,
        type=TYPES[int(arrays["decl_type"][index])],
        model=str(arrays["decl_model"][index]),
        start=date.fromisoformat(str(arrays["decl_start"][index])),
        end=date.fromisoformat(str(arrays["decl_end"][index])),
        deposited=str(arrays["decl_deposit"][index]),
        currency=str(arrays["decl_currency"][index]),
        data={str(c): float(v) for c, v in zip(codes, data, strict=True) if not np.isnan(v)},
        previous={str(c): float(v) for c, v in zip(codes, prev, strict=True) if not np.isnan(v)},
    )
