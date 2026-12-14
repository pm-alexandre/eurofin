"""Rank every company of a country by one figure: the largest companies, listed or not.

``screen("EE", "revenue", year=2024)`` lists the Estonian companies with the largest revenue in
fiscal year 2024, from the e-Business Register's open data; ``screen("LV", "net_income")`` does
the same for Latvia, from the Register of Enterprises' open data. Each value is the one
``EstonianCompany(code).financials()`` or ``LatvianCompany(regcode).financials()`` gives for that
company and year: the same report is picked (the latest filed for the fiscal year) and the same
element or column is read, with the same sign.
"""

from __future__ import annotations

import logging
from datetime import date
from typing import Any

import numpy as np
import pandas as pd

from eurofin.concepts import EE_LINE_ITEMS, LV_LINE_ITEMS, FrenchLineItem
from eurofin.sources.ariregister import AriregisterClient
from eurofin.sources.ur import REPORTS, SCALES, TABLES, UrClient

logger = logging.getLogger(__name__)

SCREEN_COLUMNS = [
    "rank",
    "company",
    "id",
    "fiscal_year",
    "period_end",
    "value",
    "currency",
    "concept",
    "accounts",
]
SCREEN_COUNTRIES = ("EE", "LV")
_EE_GROUP = "Consolidated"
_EE_PDF_GROUP = " Konsolideeritud"
_EE_NON_PROFIT = {"MTÜ", "SA", "KÜ", "AMETÜ", "MPÜ", "TÜH"}


def default_year(today: date | None = None) -> int:
    """The latest fiscal year most companies have filed for: annual reports are due mid-year.

    Example:
        >>> default_year(date(2026, 12, 14)), default_year(date(2026, 3, 1))
        (2025, 2024)
    """
    today = today or date.today()
    return today.year - 1 if today.month >= 7 else today.year - 2


def screen_metrics(country: str) -> list[str]:
    """Metrics a country can be screened on.

    Example:
        >>> "revenue" in screen_metrics("EE")
        True
    """
    country = country.upper()
    if country == "EE":
        return [i.name for i in EE_LINE_ITEMS]
    if country == "LV":
        return [i.name for i in LV_LINE_ITEMS if len(i.layouts["lv"]) == 1]
    raise ValueError(
        f"Screening covers {', '.join(SCREEN_COUNTRIES)} (every company of the country, from the "
        f"national registry's open data), not {country!r}."
    )


def _item(country: str, metric: str) -> FrenchLineItem:
    if metric not in screen_metrics(country):
        raise ValueError(
            f"Cannot screen {country} companies on {metric!r}: choose one of "
            f"{', '.join(screen_metrics(country))}."
        )
    items = EE_LINE_ITEMS if country == "EE" else LV_LINE_ITEMS
    return next(i for i in items if i.name == metric)


def screen(
    country: str,
    metric: str = "revenue",
    *,
    year: int | None = None,
    top: int = 50,
    consolidated: bool = False,
    ascending: bool = False,
    ee_client: AriregisterClient | None = None,
    lv_client: UrClient | None = None,
) -> pd.DataFrame:
    """Rank every company of a country by one figure of one fiscal year.

    Args:
        country: ``"EE"`` (Estonia) or ``"LV"`` (Latvia): every company files its accounts as open
            data there, listed or not.
        metric: A line item (``revenue``, ``net_income``, ``total_assets``...); see
            :func:`screen_metrics`.
        year: Fiscal year (by default the latest one most companies have filed for).
        top: Number of companies returned.
        consolidated: Rank groups by their consolidated figures instead of companies by their own.
        ascending: Smallest values first (largest losses for ``net_income``).

    Returns:
        A DataFrame with one row per company: ``rank``, ``company``, ``id`` (``EE:<code>`` or
        ``LV:<number>``, to pass to ``open_company``), ``fiscal_year``, ``period_end``, ``value``
        (full currency units, signed as in the statements), ``currency``, ``concept`` (the element
        or column read) and ``accounts`` (``company``, ``group`` or ``non-profit``).

    Example:
        >>> screen("EE", "revenue", year=2024, top=10)  # doctest: +SKIP
    """
    country = country.upper().strip()
    item = _item(country, metric)
    if top < 1:
        raise ValueError("top must be at least 1.")
    year = year if year is not None else default_year()
    if country == "EE":
        frame = _screen_ee(item, year, consolidated, ee_client or AriregisterClient())
    else:
        frame = _screen_lv(item, year, top, consolidated, ascending, lv_client or UrClient())
    frame = frame.sort_values(["value", "id"], ascending=[ascending, True], kind="stable").head(top)
    frame = frame.reset_index(drop=True)
    frame.insert(0, "rank", range(1, len(frame) + 1))
    return frame[SCREEN_COLUMNS]


# -- Estonia: the cached open data arrays ------------------------------------------------------------


def _ee_reports(client: AriregisterClient, year: int, consolidated: bool) -> pd.DataFrame:
    """One report per company for a fiscal year: the one ``EstonianCompany`` picks."""
    general = client._arrays("general")
    assert general is not None
    end = pd.to_datetime(pd.Series(general["end"]), format="%d.%m.%Y", errors="coerce")
    reports = pd.DataFrame(
        {
            "code": general["code"],
            "filed": general["report"],
            "completed": general["completed"],
            "file_year": general["year"],
            "consolidated": general["consolidated"],
            "form": general["form"],
            "end": end,
        }
    ).dropna(subset=["end"])
    reports["fiscal_year"] = reports["end"].dt.year - (reports["end"].dt.month <= 2)
    reports["id"] = reports["completed"].where(reports["completed"] > 0, reports["filed"])
    reports = reports[reports["fiscal_year"] == year]
    if consolidated:
        reports = reports[reports["consolidated"]]
    # The latest report of the year wins, as in EstonianCompany.annual_accounts.
    reports = reports.sort_values(["code", "end", "id"], kind="stable")
    return reports.drop_duplicates("code", keep="last")


def _ee_values(
    client: AriregisterClient, reports: pd.DataFrame, item: FrenchLineItem, consolidated: bool
) -> pd.DataFrame:
    """The item's value in each report, read like ``estonian._value``."""
    layouts = {
        layout: [
            line.code + (_EE_GROUP if layout == "ee" else _EE_PDF_GROUP) if consolidated else line.code
            for line in item.layouts.get(layout, ())
        ]
        for layout in ("ee", "ee-pdf")
    }
    wanted = layouts["ee"] + layouts["ee-pdf"]
    parts = []
    for file_year, group in reports.groupby("file_year"):
        arrays = client._arrays(f"elements-{file_year}")
        if arrays is None:
            continue
        names = arrays["elements"]
        codes = np.flatnonzero(np.isin(names, wanted))
        # A completed report's elements are published under its id, the first filing's otherwise.
        source = group["id"].where(np.isin(group["id"], arrays["report"]), group["filed"])
        rows = np.isin(arrays["element"], codes) & np.isin(arrays["report"], source.to_numpy())
        found = pd.DataFrame(
            {
                "source": arrays["report"][rows],
                "element": names[arrays["element"][rows]],
                "value": arrays["value"][rows],
            }
        ).drop_duplicates(["source", "element"], keep="first")  # the statement's own table first
        found = found.merge(group.assign(source=source)[["source", "code"]], on="source")
        parts.append(found)
    if not parts:
        return pd.DataFrame(columns=["code", "value", "concept"])
    found = pd.concat(parts, ignore_index=True)
    found["pdf"] = (~found["element"].isin(layouts["ee"])).astype(np.int8)
    # A report's XBRL elements win over its PDF figures; the elements of a line are summed.
    found = found[found["pdf"] == found.groupby("code")["pdf"].transform("min")]
    order = {name: i for i, name in enumerate(wanted)}
    found = found.assign(order=found["element"].map(order)).sort_values(["code", "order"], kind="stable")
    found["concept"] = "ee:" + found["element"]
    found["n"] = found.groupby("code").cumcount()
    concepts = found.pivot(index="code", columns="n", values="concept")
    concept = concepts[0]
    for n in concepts.columns[1:]:
        concept = concept + ("+" + concepts[n]).fillna("")
    values = found.groupby("code")["value"].sum() * item.sign + 0.0
    return pd.DataFrame(
        {"code": values.index, "value": values.to_numpy(), "concept": concept.loc[values.index].to_numpy()}
    )


def _screen_ee(
    item: FrenchLineItem, year: int, consolidated: bool, client: AriregisterClient
) -> pd.DataFrame:
    reports = _ee_reports(client, year, consolidated)
    values = _ee_values(client, reports, item, consolidated).merge(reports, on="code")
    if values.empty:
        return pd.DataFrame(columns=SCREEN_COLUMNS[1:])
    register = client._register()[["code", "name"]]
    register = register.assign(code=pd.to_numeric(register["code"], errors="coerce"))
    values = values.merge(register, on="code", how="left")
    code = values["code"].astype(np.int64).map(lambda c: f"{c:08d}")
    return pd.DataFrame(
        {
            "company": values["name"].fillna("registry code " + code).to_numpy(),
            "id": ("EE:" + code).to_numpy(),
            "fiscal_year": year,
            "period_end": values["end"].dt.date.to_numpy(),
            "value": values["value"].to_numpy(dtype=float),
            "currency": "EUR",
            "concept": values["concept"].to_numpy(),
            "accounts": np.where(
                consolidated, "group", np.where(values["form"].isin(_EE_NON_PROFIT), "non-profit", "company")
            ),
        }
    )


# -- Latvia: SQL on the open data portal ----------------------------------------------------------------

_LV_KIND = (
    "COALESCE(NULLIF(source_type, ''), CASE source_schema WHEN 'DokUGP2008v1' THEN 'UGP' "
    "WHEN 'DokUKGP2008v1' THEN 'UKGP' WHEN 'DokBNAGPv1' THEN 'BNAGP' WHEN 'DokBNAGPv3' THEN 'BNAGP' "
    "WHEN 'DokBNAGPv4' THEN 'BNAGP' END)"
)


def latvian_sql(item: FrenchLineItem, year: int, top: int, consolidated: bool, ascending: bool) -> str:
    """The SQL query ranking Latvian reports: one report per company, the latest filed for the year.

    Mirrors ``LatvianCompany.annual_accounts``: reports that cannot be dated or scaled are left
    out, the fiscal year is the closing date's year (January and February closings: the year
    before), and the latest report (closing date, then date added, then id) wins.
    """
    (line,) = item.layouts["lv"]
    column = line.code
    if not column.isidentifier():
        raise ValueError(f"Unexpected Latvian column {column!r}")
    table = TABLES[item.statement]
    kinds = "('UKGP')" if consolidated else "('UGP', 'BNAGP')"
    scales = ", ".join(f"'{s}'" for s in SCALES)
    multiplier = " ".join(f"WHEN '{s}' THEN {m}" for s, (m, _) in SCALES.items())
    value = f"t.{column} * CASE l.rounded_to_nearest {multiplier} END * {item.sign}"
    return (
        f"SELECT l.id, l.regcode, l.year_ended_on, l.currency, l.kind, {value} AS value "
        "FROM (SELECT DISTINCT ON (regcode) * FROM ("
        "SELECT id, legal_entity_registration_number AS regcode, year_ended_on, created_at, currency, "
        f'rounded_to_nearest, {_LV_KIND} AS kind FROM "{REPORTS}" '
        f"WHERE year_ended_on >= '{year}-03-01' AND year_ended_on < '{year + 1}-03-01' "
        f"AND rounded_to_nearest IN ({scales}) AND currency IS NOT NULL AND currency <> ''"
        f") r WHERE kind IN {kinds} ORDER BY regcode, year_ended_on DESC, created_at DESC, id DESC) l "
        f'JOIN "{table}" t ON t.statement_id = l.id WHERE t.{column} IS NOT NULL '
        f"ORDER BY value {'ASC' if ascending else 'DESC'}, l.regcode LIMIT {int(top)}"
    )


def _screen_lv(
    item: FrenchLineItem, year: int, top: int, consolidated: bool, ascending: bool, client: UrClient
) -> pd.DataFrame:
    rows: list[dict[str, Any]] = client.sql(latvian_sql(item, year, top, consolidated, ascending))
    regcodes = [str(r["regcode"]).zfill(11) for r in rows]
    names = client.names(regcodes) if regcodes else {}
    accounts = {"UKGP": "group", "BNAGP": "non-profit", "UGP": "company"}
    (line,) = item.layouts["lv"]
    return pd.DataFrame(
        {
            "company": [names.get(c) or f"registration number {c}" for c in regcodes],
            "id": [f"LV:{c}" for c in regcodes],
            "fiscal_year": year,
            "period_end": [date.fromisoformat(str(r["year_ended_on"])[:10]) for r in rows],
            "value": [float(r["value"]) + 0.0 for r in rows],
            "currency": [str(r["currency"]) for r in rows],
            "concept": f"lv:{line.code}",
            "accounts": [accounts.get(str(r["kind"]), "company") for r in rows],
        },
        columns=SCREEN_COLUMNS[1:],
    )
