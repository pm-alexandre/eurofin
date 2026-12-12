"""Name search for French companies with the public "API Recherche d'entreprises".

Run by the French administration (https://recherche-entreprises.api.gouv.fr), free and
without an account. Used only to turn a company name into its SIREN.
"""

from __future__ import annotations

import logging
import time
from typing import Any

import httpx

from eurofin import __version__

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

        Each result has ``siren``, ``name``, ``city``, ``postcode``, ``category``
        (PME, ETI, GE) and ``created`` (creation date).
        """
        wait = _MIN_INTERVAL - (time.monotonic() - self._last_call)
        if wait > 0:
            time.sleep(wait)
        self._last_call = time.monotonic()
        params: dict[str, str | int] = {
            "q": name,
            "per_page": min(max(limit, 1), 25),
            "etat_administratif": "A",
        }
        resp = self._http.get("/search", params=params)
        resp.raise_for_status()
        results = []
        for r in resp.json().get("results", []):
            siege = r.get("siege") or {}
            results.append(
                {
                    "siren": r["siren"],
                    "name": r.get("nom_complet") or r.get("nom_raison_sociale") or "",
                    "city": siege.get("libelle_commune") or "",
                    "postcode": siege.get("code_postal") or "",
                    "category": r.get("categorie_entreprise") or "",
                    "created": r.get("date_creation") or "",
                }
            )
        return results[:limit]
