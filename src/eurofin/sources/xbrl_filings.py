"""Client for the public filings.xbrl.org API (JSON:API) and its xBRL-JSON reports."""

from __future__ import annotations

import hashlib
import json
import logging
import re
import threading
import time
import unicodedata
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from typing import Any

import httpx

from eurofin import __version__
from eurofin.cache import DiskCache
from eurofin.exceptions import EurofinError, SourceUnavailable

logger = logging.getLogger(__name__)

BASE_URL = "https://filings.xbrl.org"
USER_AGENT = f"eurofin/{__version__} (+https://github.com/pm-alexandre/eurofin)"

_MIN_INTERVAL = 0.5  # seconds between two API calls (be polite with a free service)
_RETRY_STATUSES = {429, 500, 502, 503, 504}
_MAX_RETRIES = 5
_MAX_CONNECTION_RETRIES = 2  # when the server cannot be reached at all: say so within a minute
_CONNECT_TIMEOUT = 10.0  # seconds
_STALE_TIMEOUT = 8.0  # seconds; short, as an older saved answer can be used instead
_OUTAGE_PAUSE = 60.0  # seconds during which saved answers are used without asking again
_MAX_WAIT = 120.0  # never wait longer than this between two attempts
_REPORT_TIMEOUT = 300.0  # seconds
_PARALLEL_DOWNLOADS = 4  # reports downloaded at the same time, at most (the server is slow per file)
# Answers that change slowly are kept this long: a second command on the same company then needs
# no API call at all. A report filed since then shows up once the entry has expired.
METADATA_MAX_AGE = 12 * 3600.0  # seconds


_APOSTROPHES = str.maketrans({"\u2019": "'", "\u2018": "'", "\u02bc": "'"})
_ACCENTABLE = re.compile(r"[aeiouycn]", re.IGNORECASE)  # letters that often carry an accent


def ascii_name(text: str) -> str:
    """Remove accents and normalise apostrophes, keeping case.

    Example:
        >>> ascii_name("L\u2019Oréal")
        "L'Oreal"
    """
    decomposed = unicodedata.normalize("NFKD", text.translate(_APOSTROPHES))
    return "".join(c for c in decomposed if not unicodedata.combining(c))


def fold_name(text: str) -> str:
    """Key to compare company names: no accents, normalised apostrophes, case-folded.

    Example:
        >>> fold_name("INDUSTRIA DE DISEÑO TEXTIL") == fold_name("industria de diseno textil")
        True
    """
    return ascii_name(text).casefold()


# Legal forms that end registered names ("ENEL - SPA", "FERRARI N.V.", "SONAE - SGPS, S.A.").
_LEGAL_FORMS = frozenset(
    [
        "sa",
        "spa",
        "nv",
        "se",
        "ag",
        "plc",
        "asa",
        "ab",
        "oyj",
        "abp",
        "as",
        "sgps",
        "sas",
        "sca",
        "bv",
        "kgaa",
        "ltd",
        "limited",
        "oy",
        "sl",
        "sau",
        "aps",
        "hf",
        "ehf",
        "dd",
        "ad",
        "doo",
        "sarl",
        "sae",
        "sanv",
        "tbk",
        "aktiebolag",  # Swedish "AB" spelt out: "Investor Aktiebolag", "Sandvik Aktiebolag"
        "publ",  # Swedish "(publ)": a public company
    ]
)
# Legal forms that start registered names: Swedish "Aktiebolaget Volvo" ("the company Volvo").
_LEADING_LEGAL_FORMS = frozenset(["aktiebolaget"])


def core_name(text: str) -> str:
    """A company name without its legal form, to tell "Enel" from "Genel Energy".

    Example:
        >>> core_name("ENEL - SPA"), core_name("FERRARI N.V."), core_name("SONAE - SGPS, S.A.")
        ('enel', 'ferrari', 'sonae')
        >>> core_name("Ferrari Group PLC"), core_name("ENI S.p.A."), core_name("Sonaecom - S.G.P.S. S.A.")
        ('ferrari group', 'eni', 'sonaecom')
        >>> core_name("Aktiebolaget Volvo"), core_name("Investor Aktiebolag")
        ('volvo', 'investor')
        >>> core_name("Volvo Car AB (publ)")
        'volvo car'
    """
    # Words are split on spaces, commas and dashes; dots, slashes and apostrophes inside a word
    # go ("S.G.P.S." -> "sgps", "A/S" -> "as", "L'OREAL" -> "loreal").
    words = (re.sub(r"[^0-9a-z&]", "", word) for word in re.split(r"[\s,\-–()]+", fold_name(text)))
    tokens = [word for word in words if word]
    while len(tokens) > 1 and tokens[-1] in _LEGAL_FORMS:
        tokens.pop()
    while len(tokens) > 1 and tokens[0] in _LEADING_LEGAL_FORMS:
        tokens.pop(0)
    return " ".join(tokens)


def _retry_delay(attempt: int, resp: httpx.Response | None) -> float:
    """Seconds to wait before the next attempt.

    Honours ``Retry-After`` (seconds) when the server sends it; rate limiting (429) backs off
    harder than transient errors.
    """
    if resp is not None:
        retry_after = str(resp.headers.get("Retry-After", ""))
        if retry_after.strip().isdigit():
            return min(float(retry_after), _MAX_WAIT)
        if resp.status_code == 429:
            return min(5.0 * float(2**attempt), _MAX_WAIT)
    return min(float(2**attempt), _MAX_WAIT)


def _unavailable(reason: str) -> SourceUnavailable:
    return SourceUnavailable(
        f"filings.xbrl.org does not answer ({reason}). It holds the reports of listed groups, and what "
        "you asked for is not saved on this computer yet. Try again later; other sources still work."
    )


class XbrlFilingsClient:
    """Thin client for filings.xbrl.org with polite rate limiting and an on-disk report cache.

    Args:
        cache: Cache used for downloaded reports. Defaults to the user cache directory.
        http: Optional pre-configured ``httpx.Client`` (useful for tests).

    Example:
        >>> client = XbrlFilingsClient()  # doctest: +SKIP
        >>> client.search_entities("vinci")  # doctest: +SKIP
        [{'lei': '213800WFQ334R8UXUG83', 'name': 'VINCI'}]
    """

    def __init__(self, cache: DiskCache | None = None, http: httpx.Client | None = None) -> None:
        self.cache = cache or DiskCache()
        self._http = http or httpx.Client(
            base_url=BASE_URL,
            timeout=httpx.Timeout(60, connect=_CONNECT_TIMEOUT),
            follow_redirects=True,
            headers={"User-Agent": USER_AGENT},
        )
        self._last_call = 0.0
        self._lock = threading.Lock()  # guards _last_call and _loading
        self._down_until = 0.0  # after a failure, saved answers are used until then
        self._outdated: dict[str, float] = {}  # expired answers used during an outage: when saved
        self._downloads = threading.BoundedSemaphore(_PARALLEL_DOWNLOADS)
        self._loading: dict[str, threading.Lock] = {}  # one lock per report being downloaded

    def _wait_for_slot(self) -> None:
        """Keep API calls at least ``_MIN_INTERVAL`` apart, across threads."""
        with self._lock:
            slot = max(time.monotonic(), self._last_call + _MIN_INTERVAL)
            self._last_call = slot
        wait = slot - time.monotonic()
        if wait > 0:
            time.sleep(wait)

    def _get(
        self,
        path: str,
        params: dict[str, Any] | None = None,
        *,
        timeout: float | None = None,
        headers: dict[str, str] | None = None,
        retries: int = _MAX_RETRIES,
    ) -> httpx.Response:
        """GET with polite spacing, retrying transient network errors and 429/5xx responses.

        Raises:
            SourceUnavailable: The server still does not answer after the retries.
            httpx.HTTPStatusError: It refuses the request (404...).
        """
        limits = self._http.timeout if timeout is None else httpx.Timeout(timeout, connect=_CONNECT_TIMEOUT)
        for attempt in range(retries + 1):
            self._wait_for_slot()
            resp: httpx.Response | None = None
            try:
                resp = self._http.get(path, params=params, headers=headers, timeout=limits)
            except httpx.TransportError as exc:
                reason = type(exc).__name__
                unreachable = isinstance(exc, (httpx.ConnectError, httpx.ConnectTimeout))
                if attempt >= (min(retries, _MAX_CONNECTION_RETRIES) if unreachable else retries):
                    raise _unavailable(reason) from exc
            else:
                if resp.status_code not in _RETRY_STATUSES:
                    resp.raise_for_status()
                    return resp
                reason = f"HTTP {resp.status_code}"
                if attempt == retries:
                    raise _unavailable(reason)
            backoff = _retry_delay(attempt, resp)
            logger.warning("filings.xbrl.org: %s on %s, retrying in %.0fs", reason, path, backoff)
            time.sleep(backoff)
        raise AssertionError("unreachable")  # pragma: no cover

    def _saved_or(self, key: str, ask: Callable[..., dict[str, Any]]) -> dict[str, Any]:
        """The saved answer if it is recent, else a new one, else the expired one.

        An expired answer beats none when the server is down: the reports it lists are usually in
        the cache too. A warning gives its date, and :meth:`outdated_since` lets callers say so.
        """
        cached = self.cache.get(key, max_age=METADATA_MAX_AGE)
        if cached is not None:
            return cached
        expired = self.cache.get(key)
        if expired is None:
            answer = ask()
        else:
            try:
                if time.monotonic() < self._down_until:
                    raise SourceUnavailable("filings.xbrl.org did not answer a moment ago.")
                answer = ask(timeout=_STALE_TIMEOUT, retries=1)
            except SourceUnavailable:
                saved = self.cache.saved_at(key) or 0.0
                with self._lock:
                    first = not self._outdated
                    self._outdated[key] = saved
                    if time.monotonic() >= self._down_until:
                        self._down_until = time.monotonic() + _OUTAGE_PAUSE
                if first:
                    logger.warning(
                        "filings.xbrl.org does not answer. Using what was saved on %s: newer reports "
                        "may be missing.",
                        f"{datetime.fromtimestamp(saved):%Y-%m-%d}",
                    )
                return expired
        self.cache.set(key, answer)
        self._outdated.pop(key, None)
        return answer

    def outdated_since(self, lei: str) -> datetime | None:
        """When a company's list of reports was saved, if an expired one was used in an outage.

        Example:
            >>> client.outdated_since("213800WFQ334R8UXUG83") is None  # doctest: +SKIP
            True
        """
        saved = self._outdated.get(f"xf-filings-{lei}")
        return None if saved is None else datetime.fromtimestamp(saved)

    def search_entities(self, name: str, country: str | None = None) -> list[dict[str, str]]:
        """Search companies whose name contains ``name``, ignoring case and accents.

        Args:
            name: Part of the company name.
            country: Optional ISO 3166 alpha-2 code (``"FR"``); keeps companies that filed there.

        Returns:
            ``{"lei", "name"}`` dicts, deduplicated.

        Example:
            >>> client.search_entities("eiffage", country="FR")  # doctest: +SKIP
            [{'lei': '969500OQXKE5WDM9M994', 'name': 'EIFFAGE'}]
        """
        found = self._search(name, country)
        plain = ascii_name(name)
        if plain != name:  # the source stores most names without accents ("L'OREAL")
            found = {**found, **self._search(plain, country)}
        if not found:
            # Names stored with accents ("DISEÑO") do not match a query typed without them:
            # widen the search with single-character wildcards, then filter on folded names.
            wide = _ACCENTABLE.sub("_", plain)
            if wide != plain:
                key = fold_name(name)
                found = {lei: n for lei, n in self._search(wide, country).items() if key in fold_name(n)}
        return [{"lei": lei, "name": n} for lei, n in found.items()]

    def _search(self, pattern: str, country: str | None) -> dict[str, str]:
        """One ``ilike`` search on entity names; returns ``{lei: name}`` (cached 12 hours)."""
        key = "xf-search-" + hashlib.sha1(f"{pattern}|{country or ''}".encode()).hexdigest()[:20]
        answer = self._saved_or(key, lambda **how: {"entities": self._search_api(pattern, country, **how)})
        return dict(answer["entities"])

    def _search_api(self, pattern: str, country: str | None, **how: Any) -> dict[str, str]:
        name_filter = {"name": "name", "op": "ilike", "val": f"%{pattern}%"}
        if country is None:
            params = {"filter": json.dumps([name_filter]), "page[size]": 100}
            resp = self._get("/api/entities", params=params, **how)
            entities = resp.json()["data"]
        else:
            filters = [
                {"name": "country", "op": "eq", "val": country.upper()},
                {"name": "entity", "op": "has", "val": name_filter},
            ]
            resp = self._get(
                "/api/filings",
                params={"filter": json.dumps(filters), "include": "entity", "page[size]": 200},
                **how,
            )
            entities = resp.json().get("included", [])
        seen: dict[str, str] = {}
        for e in entities:
            seen.setdefault(e["attributes"]["identifier"], e["attributes"]["name"])
        return seen

    def get_entity(self, lei: str) -> dict[str, str] | None:
        """Return ``{"lei", "name"}`` for a LEI, or ``None`` if unknown.

        Example:
            >>> client.get_entity("213800WFQ334R8UXUG83")  # doctest: +SKIP
            {'lei': '213800WFQ334R8UXUG83', 'name': 'VINCI'}
        """
        key = f"xf-entity-{lei}"

        def ask(**how: Any) -> dict[str, Any]:
            data = self._get("/api/entities", params={"filter[identifier]": lei}, **how).json()["data"]
            if not data:
                return {"entity": None}
            attrs = data[0]["attributes"]
            return {"entity": {"lei": attrs["identifier"], "name": attrs["name"]}}

        entity = self._saved_or(key, ask)["entity"]
        return dict(entity) if entity else None

    def list_filings(self, lei: str) -> list[dict[str, Any]]:
        """List a company's filings, most recent period first.

        Args:
            lei: Legal Entity Identifier.

        Returns:
            Filing attributes plus their ``id`` (``period_end``, ``country``, ``json_url``...).

        Example:
            >>> client.list_filings("213800WFQ334R8UXUG83")[0]["period_end"]  # doctest: +SKIP
            '2025-12-31'
        """

        def ask(**how: Any) -> dict[str, Any]:
            params = {"filter[entity.identifier]": lei, "sort": "-period_end", "page[size]": 200}
            data = self._get("/api/filings", params=params, **how).json()["data"]
            return {"filings": [{"id": f["id"], **f["attributes"]} for f in data]}

        return [dict(f) for f in self._saved_or(f"xf-filings-{lei}", ask)["filings"]]

    def recent_filings(
        self,
        *,
        country: str | None = None,
        period_from: str | None = None,
        period_to: str | None = None,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        """Filings of every company, most recently added first, with the company's name and LEI.

        Args:
            country: ISO country code of the filing (``"FR"``).
            period_from: Earliest closing date (``"2025-03-01"``), inclusive.
            period_to: Latest closing date, inclusive.
            limit: Maximum number of filings (pages of 200 are read until it is reached).

        Example:
            >>> client.recent_filings(country="FR", limit=1)[0]["entity_name"]  # doctest: +SKIP
            'OVH GROUPE'
        """
        filters = [
            {"name": "period_end", "op": op, "val": val}
            for op, val in (("ge", period_from), ("le", period_to))
            if val is not None
        ]
        params: dict[str, Any] = {"sort": "-date_added", "include": "entity", "page[size]": min(limit, 200)}
        if country:
            params["filter[country]"] = country.upper()
        if filters:
            params["filter"] = json.dumps(filters)
        found: list[dict[str, Any]] = []
        page = 1
        while len(found) < limit:
            resp = self._get("/api/filings", params={**params, "page[number]": page})
            body = resp.json()
            entities = {
                item["id"]: item["attributes"]
                for item in body.get("included", [])
                if item["type"] == "entity"
            }
            for item in body["data"]:
                entity_id = ((item.get("relationships") or {}).get("entity") or {}).get("data") or {}
                entity = entities.get(entity_id.get("id"), {})
                found.append(
                    {
                        "id": item["id"],
                        **item["attributes"],
                        "entity_name": entity.get("name"),
                        "lei": entity.get("identifier"),
                    }
                )
            if not body["data"] or "next" not in body.get("links", {}):
                break
            page += 1
        return found[:limit]

    def read_range(self, path: str, start: int, end: int) -> tuple[bytes, int]:
        """Read bytes ``start`` to ``end`` (inclusive) of a file; also return the file's size.

        Used to pick a few small files out of a filing package (a zip of tens of MB) without
        downloading all of it.

        Example:
            >>> data, size = client.read_range("/.../report.zip", 0, 3)  # doctest: +SKIP
            >>> data
            b'PK\\x03\\x04'
        """
        resp = self._get(path, headers={"Range": f"bytes={start}-{end}"}, timeout=_REPORT_TIMEOUT)
        if resp.status_code != 206:
            raise EurofinError(f"filings.xbrl.org did not serve a partial download of {path}")
        total = resp.headers.get("Content-Range", "").rpartition("/")[2]
        return resp.content, int(total) if total.isdigit() else -1

    def load_report(self, filing_id: str, json_url: str) -> dict[str, Any]:
        """Return a filing's xBRL-JSON document, from the cache when possible.

        Args:
            filing_id: The filing id (cache key).
            json_url: Relative path of the xBRL-JSON file, as listed by :meth:`list_filings`.

        Example:
            >>> report = client.load_report("4393", "/2138.../VINCI-2025-12-31-1-fr.json")  # doctest: +SKIP
            >>> len(report["facts"]) > 0  # doctest: +SKIP
            True
        """
        cached = self.cache.get(filing_id)
        if cached is not None:
            return cached
        with self._lock:
            loading = self._loading.setdefault(filing_id, threading.Lock())
        with loading:  # a report asked for twice at once (prefetch and use) is downloaded once
            cached = self.cache.get(filing_id)
            if cached is not None:
                return cached
            with self._downloads:
                logger.info("Downloading filing %s from %s", filing_id, json_url)
                # Reports weigh several MB and the server can be slow: allow a long read timeout.
                report: dict[str, Any] = self._get(json_url, timeout=_REPORT_TIMEOUT).json()
            self.cache.set(filing_id, report)
            return report

    def prefetch(self, reports: Iterable[tuple[str, str]]) -> None:
        """Download several reports at once (up to 4 in parallel) into the cache.

        filings.xbrl.org serves each report slowly (often 20 s or more for 7 MB), so fetching
        the reports of several years or companies side by side saves most of the wait. Errors
        are left for the later :meth:`load_report` call to raise.

        Args:
            reports: ``(filing_id, json_url)`` pairs; cached ones are skipped.

        Example:
            >>> vinci = Company("Vinci").filings()[:3]  # doctest: +SKIP
            >>> client.prefetch([(f.id, f.json_url) for f in vinci])  # doctest: +SKIP
        """
        missing = list(dict.fromkeys((i, url) for i, url in reports if not self.cache.has(i)))
        if len(missing) < 2:
            return  # nothing to gain: the caller downloads it when it needs it
        with ThreadPoolExecutor(max_workers=_PARALLEL_DOWNLOADS, thread_name_prefix="eurofin") as pool:
            for future in [pool.submit(self.load_report, i, url) for i, url in missing]:
                try:
                    future.result()
                except Exception as exc:  # noqa: BLE001 - load_report raises it again where it matters
                    logger.debug("Prefetch failed: %s", exc)
