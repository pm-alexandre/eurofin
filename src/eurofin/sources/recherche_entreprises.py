"""Name search for French companies with the public "API Recherche d'entreprises".

Run by the French administration (https://recherche-entreprises.api.gouv.fr), free and
without an account. Used only to turn a company name into its SIREN.
"""

from __future__ import annotations

import logging
import re
import time
from typing import Any

import httpx

from eurofin import __version__
from eurofin.sources.xbrl_filings import fold_name

logger = logging.getLogger(__name__)

BASE_URL = "https://recherche-entreprises.api.gouv.fr"
USER_AGENT = f"eurofin/{__version__} (+https://github.com/pm-alexandre/eurofin)"
_MIN_INTERVAL = 0.2  # the service allows 7 requests per second


class FrenchCompanySearch:
    """Search French companies by name.

    Example:
        >>> FrenchCompanySearch().search("michelin", limit=1)  # doctest: +SKIP
        [{'siren': '855200887', 'name': 'COMPAGNIE GENERALE DES ETABLISSEMENTS MICHELIN', ...}]
    """

    def __init__(self, http: httpx.Client | None = None) -> None:
        self._http = http or httpx.Client(base_url=BASE_URL, timeout=30, headers={"User-Agent": USER_AGENT})
        self._last_call = 0.0

    def search(self, name: str, *, limit: int = 10) -> list[dict[str, Any]]:
        """Return up to ``limit`` active companies matching ``name``, best matches first.

        The public API does not rank by size, so large companies (GE, ETI) are fetched
        separately and ranked by revenue: "michelin" gives the Michelin group, not the many
        small companies with that name. Exact name matches come first. Sole traders
        (entrepreneurs individuels) are left out: they file no accounts.

        Each result has ``siren``, ``name``, ``legal_name``, ``acronym``, ``city``,
        ``postcode``, ``category`` (PME, ETI, GE), ``created`` (creation date) and ``revenue``
        (latest known turnover in euros, or ``None``).

        Example:
            >>> [m["siren"] for m in FrenchCompanySearch().search("michelin", limit=2)]  # doctest: +SKIP
            ['855200887', '855200507']
        """
        large = self._query(name, 25, categorie_entreprise="GE,ETI")
        others = self._query(name, min(max(limit, 1), 25))
        seen: set[str] = set()
        merged = []
        for r in sorted(large, key=lambda r: -(r["revenue"] or 0)) + others:
            if r["siren"] not in seen:
                seen.add(r["siren"])
                merged.append(r)
        ordered = sorted(enumerate(merged), key=lambda pair: (match_tier(name, pair[1]), pair[0]))
        return [r for _, r in ordered][:limit]

    def _query(self, name: str, per_page: int, **filters: str) -> list[dict[str, Any]]:
        wait = _MIN_INTERVAL - (time.monotonic() - self._last_call)
        if wait > 0:
            time.sleep(wait)
        self._last_call = time.monotonic()
        params: dict[str, str | int] = {
            "q": name,
            "per_page": per_page,
            "etat_administratif": "A",
            "est_entrepreneur_individuel": "false",
            **filters,
        }
        resp = self._http.get("/search", params=params)
        resp.raise_for_status()
        return [_result(r) for r in resp.json().get("results", [])]


def _result(r: dict[str, Any]) -> dict[str, Any]:
    siege = r.get("siege") or {}
    finances = {y: f for y, f in (r.get("finances") or {}).items() if f and f.get("ca") is not None}
    return {
        "siren": r["siren"],
        "name": r.get("nom_complet") or r.get("nom_raison_sociale") or "",
        "legal_name": r.get("nom_raison_sociale") or "",
        "acronym": r.get("sigle") or "",
        "city": siege.get("libelle_commune") or "",
        "postcode": siege.get("code_postal") or "",
        "category": r.get("categorie_entreprise") or "",
        "created": r.get("date_creation") or "",
        "revenue": float(finances[max(finances)]["ca"]) if finances else None,
    }


def match_tier(query: str, r: dict[str, Any]) -> int:
    """How well a search result matches, best first.

    0: large company (GE, ETI) with this exact name or acronym; 1: large company whose name
    has every word searched; 2: smaller company with this exact name; 3: anything else.

    Example:
        >>> match_tier("cgem", {"name": "COMPAGNIE GENERALE ... (CGEM)", "legal_name": "...",
        ...                     "acronym": "CGEM", "category": "GE"})
        0
    """
    key = fold_name(query)
    names = {fold_name(r[f]) for f in ("name", "legal_name", "acronym") if r[f]}
    large = r["category"] in ("GE", "ETI")
    if key in names:
        return 0 if large else 2
    words = set(re.findall(r"\w+", key))
    if large and words <= set(re.findall(r"\w+", " ".join(names))):
        return 1
    return 3
