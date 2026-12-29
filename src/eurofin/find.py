"""Find a company by name everywhere at once: listed companies and national registries.

``find_company("tallink")`` searches the listed companies of filings.xbrl.org and the national
registries eurofin reads (all but Romania, whose registry has no name search; Denmark and the UK
when their credentials are set), and returns the id to pass to ``open_company`` or
``eurofin show`` for each match.
"""

from __future__ import annotations

import logging
import os
import re
import unicodedata
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import pandas as pd

from eurofin.sources.ariregister import AriregisterClient
from eurofin.sources.brreg import BrregClient
from eurofin.sources.companies_house import CompaniesHouseClient
from eurofin.sources.cvr_search import DanishCompanySearch
from eurofin.sources.nbb import NbbClient
from eurofin.sources.prh import PrhClient
from eurofin.sources.recherche_entreprises import FrenchCompanySearch
from eurofin.sources.ruz import RuzClient
from eurofin.sources.statec import StatecClient
from eurofin.sources.ur import UrClient
from eurofin.sources.xbrl_filings import XbrlFilingsClient

logger = logging.getLogger(__name__)

FIND_COLUMNS = ["company", "id", "country", "source", "details"]
FIND_SOURCES = ("listed", "FR", "GB", "DK", "FI", "LV", "EE", "NO", "BE", "LU", "SK")
_SOURCE_NAMES = {
    "listed": "listed (ESEF, filings.xbrl.org)",
    "FR": "French registry (SIREN; accounts need an INPI account)",
    "GB": "Companies House (UK)",
    "DK": "Danish CVR register",
    "FI": "Finnish trade register (PRH)",
    "LV": "Latvian Register of Enterprises",
    "EE": "Estonian e-Business Register",
    "NO": "Norwegian register of legal entities (Brønnøysund)",
    "BE": "National Bank of Belgium (Central Balance Sheet Office)",
    "LU": "STATEC Centrale des bilans (Luxembourg open data)",
    "SK": "Slovak register of legal persons (RPO)",
}

Row = dict[str, str]


def _listed(name: str, limit: int) -> list[Row]:
    return [
        {"company": r["name"], "id": r["lei"], "country": "", "details": "listed: annual reports in ESEF"}
        for r in XbrlFilingsClient().search_entities(name)[:limit]
    ]


def _french(name: str, limit: int) -> list[Row]:
    rows = []
    for r in FrenchCompanySearch().search(name, limit=limit):
        details = [str(r.get("category") or ""), str(r.get("city") or "")]
        if r.get("revenue"):
            details.append(f"revenue EUR {float(r['revenue']):,.0f}")
        rows.append(
            {
                "company": str(r["name"]),
                "id": str(r["siren"]),
                "country": "FR",
                "details": ", ".join(d for d in details if d),
            }
        )
    return rows


def _british(name: str, limit: int) -> list[Row]:
    return [
        {
            "company": r["name"],
            "id": f"GB:{r['number']}",
            "country": "GB",
            "status": r["status"],
            "details": ", ".join(r[k] for k in ("type", "status") if r.get(k)),
        }
        for r in CompaniesHouseClient().search(name, limit=limit)
    ]


def _danish(name: str, limit: int) -> list[Row]:
    return [
        {
            "company": str(r["name"]),
            "id": f"DK:{r['cvr']}",
            "country": "DK",
            "status": str(r.get("status") or ""),
            "details": ", ".join(str(r.get(k) or "") for k in ("form", "city", "status") if r.get(k)),
        }
        for r in DanishCompanySearch().search(name, limit=limit)
    ]


def _finnish(name: str, limit: int) -> list[Row]:
    return [
        {
            "company": r["name"],
            "id": f"FI:{r['business_id']}",
            "country": "FI",
            "status": r["status"],
            "details": ", ".join(r[k] for k in ("form", "city", "status") if r.get(k)),
        }
        for r in sorted(
            (r for r in PrhClient().search(name, limit=limit * 3) if _matches(name, r["name"])),
            key=lambda r: not _matches(name, r["name"], whole_words=True),
        )
    ][:limit]


def _latvian(name: str, limit: int) -> list[Row]:
    return [
        {
            "company": r["name"],
            "id": f"LV:{r['regcode']}",
            "country": "LV",
            "status": r["status"],
            "details": ", ".join(r[k] for k in ("form", "status") if r.get(k)),
        }
        for r in UrClient().search(name, limit=limit)
    ]


def _estonian(name: str, limit: int) -> list[Row]:
    return [
        {
            "company": r["name"],
            "id": f"EE:{r['code']}",
            "country": "EE",
            "status": r["status"],
            "details": ", ".join(r[k] for k in ("form", "status") if r.get(k)),
        }
        for r in AriregisterClient().search(name, limit=limit)
    ]


def _norwegian(name: str, limit: int) -> list[Row]:
    return [
        {
            "company": r["name"],
            "id": f"NO:{r['number']}",
            "country": "NO",
            "status": r["status"],
            "details": ", ".join(r[k] for k in ("form", "status") if r.get(k)),
        }
        for r in BrregClient().search(name, limit=limit)
    ]


def _belgian(name: str, limit: int) -> list[Row]:
    return [
        {
            "company": r["name"],
            "id": f"BE:{r['number']}",
            "country": "BE",
            "status": r["status"],
            "details": ", ".join(r[k] for k in ("form", "status", "town") if r.get(k)),
        }
        for r in NbbClient().search(name, limit=limit)
    ]


def _luxembourg(name: str, limit: int) -> list[Row]:
    return [
        {"company": r["name"], "id": f"LU:{r['number']}", "country": "LU", "details": ""}
        for r in StatecClient().search(name, limit=limit)
    ]


def _slovak(name: str, limit: int) -> list[Row]:
    return [
        {
            "company": r["name"],
            "id": f"SK:{r['ico']}",
            "country": "SK",
            "status": r["status"],
            "details": r["status"],
        }
        for r in RuzClient().search(name, limit=limit)
    ]


def _fold(text: str) -> str:
    return unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().casefold()


def _matches(query: str, name: str, *, whole_words: bool = False) -> bool:
    """Every word of the query appears in the name (the Finnish register also returns fuzzy matches).

    Example:
        >>> name = "Metallinkiillotus Oy"
        >>> _matches("tallink", name), _matches("tallink", name, whole_words=True)
        (True, False)
    """
    folded = _fold(name)
    words = _fold(query).split()
    if whole_words:
        return all(re.search(rf"\b{re.escape(word)}\b", folded) for word in words)
    return all(word in folded for word in words)


_SEARCHES: dict[str, Callable[[str, int], list[Row]]] = {
    "listed": _listed,
    "FR": _french,
    "GB": _british,
    "DK": _danish,
    "FI": _finnish,
    "LV": _latvian,
    "EE": _estonian,
    "NO": _norwegian,
    "BE": _belgian,
    "LU": _luxembourg,
    "SK": _slovak,
}
# How each registry says that a company is in business ("status" of its rows).
_ACTIVE = {
    "GB": "active",
    "DK": "NORMAL",
    "FI": "active",
    "LV": "active",
    "EE": "Registrisse kantud",
    "NO": "active",
    "BE": "normal",
    "SK": "active",
}


def is_active(row: Row) -> bool:
    """Whether the registry says the company is in business; ``True`` when it does not say.

    Example:
        >>> is_active({"country": "LV", "status": "closed"}), is_active({"country": "LU"})
        (False, True)
    """
    return not row.get("status") or row["status"] == _ACTIVE.get(row["country"], row["status"])


def search_sources(
    name: str, sources: Sequence[str], limit: int
) -> tuple[dict[str, list[Row]], dict[str, str]]:
    """Matches of each source, searched side by side, and the message of each one that failed."""
    results: dict[str, list[Row]] = {}
    errors: dict[str, str] = {}
    with ThreadPoolExecutor(max_workers=max(len(sources), 1)) as pool:
        futures = {source: pool.submit(_SEARCHES[source], name, limit) for source in sources}
        for source, future in futures.items():
            try:
                results[source] = future.result()
            except Exception as exc:  # one registry down must not hide the others' matches
                logger.warning("Search in %s failed: %s", _SOURCE_NAMES[source], exc)
                errors[source] = str(exc)
    return results, errors


def search_source(source: str, name: str, limit: int) -> list[Row]:
    """Matches of one source; its failure is raised, not logged."""
    return _SEARCHES[source](name, limit)


def _default_sources() -> list[str]:
    """Sources searched when none is named: those that need no download or account."""
    sources = ["listed", "FR", "FI", "LV", "NO", "BE", "SK"]
    if os.environ.get("CVR_USERNAME") and os.environ.get("CVR_PASSWORD"):
        sources.insert(2, "DK")
    if os.environ.get("CH_API_KEY"):
        sources.insert(2, "GB")
    if AriregisterClient().has_register():
        sources.append("EE")
    if StatecClient().has_data():
        sources.append("LU")
    return sources


def find_company(name: str, *, sources: Sequence[str] | None = None, limit: int = 5) -> pd.DataFrame:
    """Search a company name in every source at once, listed companies first.

    Args:
        name: Part of the company name, case-insensitive (``"tallink"``).
        sources: Where to search, among ``"listed"`` (EU-listed companies), ``"FR"``, ``"GB"``,
            ``"DK"``, ``"FI"``, ``"LV"``, ``"EE"``, ``"NO"``, ``"BE"``, ``"LU"`` and ``"SK"``. By
            default every source that needs no account or download: listed, France, Finland, Latvia,
            Norway, Belgium, Slovakia; the UK when ``CH_API_KEY`` is set; Denmark when CVR
            credentials are set; Estonia once its register is cached (after a first Estonian
            search or lookup);
            Luxembourg once a yearly file is cached.
        limit: Matches per source.

    Returns:
        A DataFrame with ``company``, ``id`` (to pass to ``open_company`` or ``eurofin show``:
        an LEI, a SIREN, or a national number with its country prefix such as ``EE:10238429``),
        ``country``, ``source`` and ``details``. Sources that failed are listed in
        ``frame.attrs["errors"]`` (``{source: message}``); the others' matches are still returned.

    Example:
        >>> find_company("tallink")  # doctest: +SKIP
    """
    chosen = [s if s == "listed" else s.upper() for s in (sources or _default_sources())]
    unknown = [s for s in chosen if s not in _SEARCHES]
    if unknown:
        raise ValueError(f"Unknown source {unknown[0]!r}: choose among {', '.join(FIND_SOURCES)}.")
    if not name.strip():
        raise ValueError("Give part of the company name to search for.")
    results, errors = search_sources(name, chosen, limit)
    rows: list[dict[str, Any]] = [
        {**row, "source": _SOURCE_NAMES[source]} for source in chosen for row in results.get(source, [])
    ]
    frame = pd.DataFrame(rows, columns=FIND_COLUMNS)
    frame.attrs["errors"] = errors
    return frame
