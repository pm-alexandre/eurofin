"""Stock tickers to LEIs, with Wikidata (free, no account).

Wikidata records the stock exchanges a company is listed on, with the ticker on each one,
and the company's LEI. Coverage is good for large and mid caps, patchier for small caps.
"""

from __future__ import annotations

import logging
import re
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx

from eurofin import __version__
from eurofin.cache import DiskCache

logger = logging.getLogger(__name__)

SPARQL_URL = "https://query.wikidata.org/sparql"
USER_AGENT = f"eurofin/{__version__} (+https://github.com/pm-alexandre/eurofin)"
_CACHE_DAYS = 30

# Yahoo-style suffixes ("MC.PA") -> words found in the exchange's Wikidata name.
EXCHANGE_SUFFIXES: dict[str, tuple[str, ...]] = {
    "PA": ("Paris",),
    "AS": ("Amsterdam",),
    "BR": ("Brussels",),
    "LS": ("Lisbon",),
    "IR": ("Dublin", "Irish"),
    "DE": ("Frankfurt", "Xetra", "Deutsche Börse"),
    "F": ("Frankfurt", "Xetra", "Deutsche Börse"),
    "MC": ("Madrid", "Spanish"),
    "MI": ("Italiana", "Milan"),
    "ST": ("Stockholm",),
    "HE": ("Helsinki",),
    "CO": ("Copenhagen",),
    "OL": ("Oslo",),
    "VI": ("Vienna", "Wiener"),
    "WA": ("Warsaw",),
    "AT": ("Athens",),
}
US_EXCHANGES = ("Nasdaq", "New York Stock Exchange", "NYSE")

_TICKER_RE = re.compile(r"^([A-Za-z0-9]{1,6})(?:\.([A-Za-z]{1,2}))?$")

_QUERY = """
SELECT ?item ?itemLabel ?ticker ?exchangeLabel ?lei WHERE {
  ?item p:P414 ?listing .
  ?listing ps:P414 ?exchange ; pq:P249 ?ticker .
  FILTER(UCASE(STR(?ticker)) = "%s")
  OPTIONAL { ?item wdt:P1278 ?lei }
  SERVICE wikibase:label { bd:serviceParam wikibase:language "en". }
}
"""

# Companies whose name or alias matches a search, with their LEI (Wikidata's own name search).
_NAME_QUERY = """
SELECT ?item ?itemLabel ?lei WHERE {
  SERVICE wikibase:mwapi {
    bd:serviceParam wikibase:endpoint "www.wikidata.org" ; wikibase:api "EntitySearch" ;
      mwapi:search "%s" ; mwapi:language "en" ; mwapi:limit "10" .
    ?item wikibase:apiOutputItem mwapi:item .
  }
  ?item wdt:P1278 ?lei .
  SERVICE wikibase:label { bd:serviceParam wikibase:language "en". }
}
"""


@dataclass(frozen=True, slots=True)
class Listing:
    """One company listed under a ticker on one exchange."""

    name: str
    ticker: str
    exchange: str
    lei: str | None

    @property
    def in_us(self) -> bool:
        """True if the exchange is a US one (Nasdaq, NYSE)."""
        return any(word in self.exchange for word in US_EXCHANGES)


def split_ticker(query: str) -> tuple[str, str | None] | None:
    """Split ``"MC.PA"`` into ``("MC", "PA")``; ``None`` if it cannot be a ticker.

    Example:
        >>> split_ticker("mc.pa"), split_ticker("ASML"), split_ticker("Air Liquide")
        (('MC', 'PA'), ('ASML', None), None)
    """
    match = _TICKER_RE.match(query.strip())
    if match is None:
        return None
    symbol, suffix = match.groups()
    return symbol.upper(), suffix.upper() if suffix else None


def on_exchange(listing: Listing, suffix: str | None) -> bool:
    """True if ``listing`` is on the exchange a Yahoo-style suffix designates (always without one).

    Example:
        >>> on_exchange(Listing("LVMH", "MC", "Euronext Paris", None), "PA")
        True
    """
    if suffix is None:
        return True
    return any(word.casefold() in listing.exchange.casefold() for word in EXCHANGE_SUFFIXES.get(suffix, ()))


class TickerLookup:
    """Find the companies listed under a ticker.

    Example:
        >>> [(x.name, x.exchange) for x in TickerLookup().lookup("MC")]  # doctest: +SKIP
        [('LVMH', 'Euronext Paris'), ('Moelis & Company', 'New York Stock Exchange'), ...]
    """

    def __init__(self, http: httpx.Client | None = None, cache: DiskCache | None = None) -> None:
        self._http = http or httpx.Client(timeout=30, headers={"User-Agent": USER_AGENT})
        self._cache = cache or DiskCache()

    def lookup(self, symbol: str) -> list[Listing]:
        """Every listing of ``symbol`` (without exchange suffix) known to Wikidata.

        Results are cached for 30 days. If Wikidata cannot be reached, returns ``[]``.
        """
        symbol = symbol.strip().upper()
        if not re.fullmatch(r"[A-Z0-9]{1,6}", symbol):
            return []
        key = f"ticker-{symbol}"
        cached = self._cache.get(key)
        if cached and _fresh(cached.get("fetched", "")):
            return [Listing(**x) for x in cached["listings"]]
        try:
            resp = self._http.get(SPARQL_URL, params={"query": _QUERY % symbol, "format": "json"})
            resp.raise_for_status()
            rows = resp.json()["results"]["bindings"]
        except (httpx.HTTPError, ValueError, KeyError) as exc:
            logger.warning("Ticker lookup unavailable (Wikidata): %s", exc)
            return []
        listings = sorted({_listing(row) for row in rows}, key=lambda x: (x.name, x.exchange))
        self._cache.set(
            key,
            {"fetched": datetime.now(timezone.utc).isoformat(), "listings": [asdict(x) for x in listings]},
        )
        return listings

    def by_name(self, name: str) -> list[tuple[str, str]]:
        """Companies Wikidata knows under ``name`` (their usual name or an alias), with an LEI.

        For the companies whose registered name is not the one people use: "Inditex" is
        registered as "INDUSTRIA DE DISEÑO TEXTIL, S.A.". Results are cached for 30 days. If
        Wikidata cannot be reached, returns ``[]``.

        Returns:
            ``[(lei, label)]``, best matches first.

        Example:
            >>> TickerLookup().by_name("Inditex")  # doctest: +SKIP
            [('549300TTCXZOGZM2EY83', 'Inditex')]
        """
        search = re.sub(r'["\\{}<>]', " ", name).strip()
        if len(search) < 3:
            return []
        key = f"wikidata-name-{search.lower()}"
        cached = self._cache.get(key)
        if cached and _fresh(cached.get("fetched", "")):
            return [(lei, label) for lei, label in cached["companies"]]
        try:
            resp = self._http.get(SPARQL_URL, params={"query": _NAME_QUERY % search, "format": "json"})
            resp.raise_for_status()
            rows = resp.json()["results"]["bindings"]
        except (httpx.HTTPError, ValueError, KeyError) as exc:
            logger.warning("Name lookup unavailable (Wikidata): %s", exc)
            return []
        companies = list(dict.fromkeys((row["lei"]["value"], row["itemLabel"]["value"]) for row in rows))
        self._cache.set(key, {"fetched": datetime.now(timezone.utc).isoformat(), "companies": companies})
        return companies


def _listing(row: dict[str, Any]) -> Listing:
    def value(name: str) -> str | None:
        cell = row.get(name)
        return str(cell["value"]) if cell else None

    return Listing(
        name=value("itemLabel") or "",
        ticker=(value("ticker") or "").upper(),
        exchange=value("exchangeLabel") or "",
        lei=value("lei"),
    )


def _fresh(fetched: str) -> bool:
    try:
        when = datetime.fromisoformat(fetched)
    except ValueError:
        return False
    return datetime.now(timezone.utc) - when < timedelta(days=_CACHE_DAYS)
