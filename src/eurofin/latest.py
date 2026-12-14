"""The latest reports filed across Europe (filings.xbrl.org), newest first."""

from __future__ import annotations

from datetime import date, timedelta

import pandas as pd

from eurofin.filing import _absolute
from eurofin.sources.xbrl_filings import XbrlFilingsClient

LATEST_COLUMNS = [
    "company",
    "lei",
    "country",
    "period_end",
    "fiscal_year",
    "added",
    "errors",
    "viewer_url",
    "filing_id",
]


def _fiscal_year(period_end: date) -> int:
    return period_end.year - 1 if period_end.month <= 2 else period_end.year


def latest_filings(
    country: str | None = None,
    *,
    year: int | None = None,
    limit: int = 50,
    client: XbrlFilingsClient | None = None,
) -> pd.DataFrame:
    """The reports most recently added to filings.xbrl.org, newest first.

    Annual and interim reports alike (a closing date other than the company's year end is an
    interim report). Pass a row's ``lei`` to :class:`~eurofin.Company` to read it.

    Args:
        country: ISO country code, e.g. ``"FR"``; every country by default.
        year: Fiscal year of the reports (a closing date in January or February counts for
            the previous year, as everywhere in eurofin).
        limit: Maximum number of reports.
        client: Optional filings.xbrl.org client.

    Returns:
        DataFrame with the columns ``company``, ``lei``, ``country``, ``period_end``,
        ``fiscal_year``, ``added`` (date it reached filings.xbrl.org), ``errors`` (validation
        errors found), ``viewer_url`` and ``filing_id``.

    Example:
        >>> from eurofin import latest_filings
        >>> latest_filings("FR", limit=5)  # doctest: +SKIP
        >>> latest_filings("DK", year=2025, limit=200).company.tolist()  # doctest: +SKIP
    """
    if limit < 1:
        raise ValueError("limit must be at least 1.")
    period_from = f"{year}-03-01" if year is not None else None
    period_to = (date(year + 1, 3, 1) - timedelta(days=1)).isoformat() if year is not None else None
    rows = []
    for attrs in (client or XbrlFilingsClient()).recent_filings(
        country=country, period_from=period_from, period_to=period_to, limit=limit
    ):
        period_end = date.fromisoformat(attrs["period_end"])
        added = attrs.get("date_added")
        rows.append(
            {
                "company": attrs.get("entity_name"),
                "lei": attrs.get("lei"),
                "country": attrs.get("country"),
                "period_end": period_end,
                "fiscal_year": _fiscal_year(period_end),
                "added": date.fromisoformat(added[:10]) if added else None,
                "errors": attrs.get("error_count"),
                "viewer_url": _absolute(attrs.get("viewer_url")),
                "filing_id": str(attrs["id"]),
            }
        )
    frame = pd.DataFrame(rows, columns=LATEST_COLUMNS)
    frame.attrs["country"] = country
    frame.attrs["year"] = year
    return frame
