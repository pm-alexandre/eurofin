"""Client for the public filings.xbrl.org API and helpers to read xBRL-JSON reports."""

from __future__ import annotations

from typing import Any

import httpx

from eurofin import __version__

BASE_URL = "https://filings.xbrl.org"
USER_AGENT = f"eurofin/{__version__} (+https://github.com/pm-alexandre/eurofin)"

# Candidate IFRS concepts, in order of preference. The concept actually used is
# always returned alongside the value, so the choice is never silent.
REVENUE_CONCEPTS = ("ifrs-full:Revenue", "ifrs-full:RevenueFromContractsWithCustomers")
NET_INCOME_CONCEPTS = ("ifrs-full:ProfitLossAttributableToOwnersOfParent",)

# Dimensions every fact carries; a fact with no other dimension is a consolidated total.
_CORE_DIMENSIONS = {"concept", "entity", "period", "unit", "language"}

Report = dict[str, Any]


def _client() -> httpx.Client:
    return httpx.Client(
        base_url=BASE_URL,
        timeout=60,
        follow_redirects=True,
        headers={"User-Agent": USER_AGENT},
    )


def find_entity(name: str) -> list[dict[str, str]]:
    """Search companies by name on filings.xbrl.org.

    Args:
        name: Company name, or part of it.

    Returns:
        One dict per match with keys ``id``, ``lei`` and ``name``.

    Example:
        >>> find_entity("VINCI")  # doctest: +SKIP
        [{'id': '3056', 'lei': '213800WFQ334R8UXUG83', 'name': 'VINCI'}]
    """
    with _client() as client:
        resp = client.get("/api/entities", params={"filter[name]": name})
        resp.raise_for_status()
    return [
        {"id": e["id"], "lei": e["attributes"]["identifier"], "name": e["attributes"]["name"]}
        for e in resp.json()["data"]
    ]


def list_filings(lei: str) -> list[dict[str, Any]]:
    """List a company's ESEF filings, most recent period first.

    Args:
        lei: Legal Entity Identifier of the company.

    Returns:
        Filing attributes as returned by the API (``period_end``, ``json_url``, ``error_count``...).

    Example:
        >>> list_filings("213800WFQ334R8UXUG83")[0]["period_end"]  # doctest: +SKIP
        '2025-12-31'
    """
    with _client() as client:
        resp = client.get(
            "/api/filings",
            params={"filter[entity.identifier]": lei, "sort": "-period_end", "page[size]": 100},
        )
        resp.raise_for_status()
    return [f["attributes"] for f in resp.json()["data"]]


def load_report(json_url: str) -> Report:
    """Download a filing in xBRL-JSON format.

    Args:
        json_url: Relative path given by the ``json_url`` attribute of a filing.

    Returns:
        The parsed xBRL-JSON document (``documentInfo`` and ``facts``).

    Example:
        >>> report = load_report(list_filings(lei)[0]["json_url"])  # doctest: +SKIP
    """
    with _client() as client:
        resp = client.get(json_url)
        resp.raise_for_status()
    result: Report = resp.json()
    return result


def _is_fiscal_year(period: str, year: int) -> bool:
    """True if an xBRL-JSON duration period covers calendar year ``year``."""
    return period == f"{year}-01-01T00:00:00/{year + 1}-01-01T00:00:00"


def get_fact(report: Report, concept: str, year: int) -> float | None:
    """Return the consolidated (non-dimensional) value of a concept for a fiscal year.

    Args:
        report: An xBRL-JSON report, as returned by :func:`load_report`.
        concept: Full concept name, e.g. ``"ifrs-full:ProfitLoss"``.
        year: Calendar fiscal year.

    Returns:
        The value, or ``None`` if the concept is not reported for that year.

    Example:
        >>> get_fact(report, "ifrs-full:ProfitLoss", 2025)  # doctest: +SKIP
        5275000000.0
    """
    for fact in report["facts"].values():
        dims = fact["dimensions"]
        if (
            dims.get("concept") == concept
            and _is_fiscal_year(dims.get("period", ""), year)
            and set(dims) <= _CORE_DIMENSIONS
            and fact.get("value") is not None
        ):
            return float(fact["value"])
    return None


def first_fact(report: Report, concepts: tuple[str, ...], year: int) -> tuple[str, float] | None:
    """Return the first concept of ``concepts`` reported for ``year``, with its value.

    Args:
        report: An xBRL-JSON report.
        concepts: Candidate concept names, in order of preference.
        year: Calendar fiscal year.

    Returns:
        ``(concept, value)`` so the caller always knows which concept was used, or ``None``.

    Example:
        >>> first_fact(report, REVENUE_CONCEPTS, 2025)  # doctest: +SKIP
        ('ifrs-full:RevenueFromContractsWithCustomers', 75372000000.0)
    """
    for concept in concepts:
        value = get_fact(report, concept, year)
        if value is not None:
            return concept, value
    return None
