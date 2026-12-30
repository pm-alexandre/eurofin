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
import math
import re
from datetime import date
from typing import Any

import numpy as np
import pandas as pd

from eurofin._growth import SAME_LENGTH
from eurofin.concepts import EE_LINE_ITEMS, LV_LINE_ITEMS, RO_LINE_ITEMS, FrenchLineItem
from eurofin.ratios import AccountsKind, Ratio, get_ratio, is_ratio, ratios_for
from eurofin.sources.anaf import AnafClient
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
GROWTH_COLUMNS = ["start_year", "start_value", "change", "change_pct"]
GROWTH_MIN_REVENUE = 1_000_000.0  # tiny companies grow a thousandfold: they would fill the ranking
SCREEN_COUNTRIES = ("EE", "LV", "RO")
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


def screen_metrics(country: str, *, consolidated: bool = False) -> list[str]:
    """Metrics a country can be screened on: line items, then ratios.

    Example:
        >>> "revenue" in screen_metrics("EE"), "net_margin" in screen_metrics("LV")
        (True, True)
    """
    items = [i.name for i in _line_items(country)]
    kind: AccountsKind = "consolidated" if consolidated else "statutory"
    return items + [r.name for r in ratios_for(kind) if set(r.inputs) <= set(items)]


def _line_items(country: str) -> list[FrenchLineItem]:
    country = country.upper()
    if country == "EE":
        return list(EE_LINE_ITEMS)
    if country == "LV":
        return [i for i in LV_LINE_ITEMS if len(i.layouts["lv"]) == 1]
    if country == "RO":
        return list(RO_LINE_ITEMS)
    raise ValueError(
        f"Screening covers {', '.join(SCREEN_COUNTRIES)} (every company of the country, from the "
        f"national registry's open data), not {country!r}."
    )


def _item(country: str, metric: str) -> FrenchLineItem:
    for item in _line_items(country):
        if item.name == metric:
            return item
    raise ValueError(
        f"Cannot screen {country} companies on {metric!r}: choose one of "
        f"{', '.join(screen_metrics(country))}."
    )


def _ratio(country: str, metric: str, consolidated: bool) -> Ratio | None:
    if metric in {i.name for i in _line_items(country)} or not is_ratio(metric):
        return None
    if metric not in screen_metrics(country, consolidated=consolidated):
        kind = "groups" if consolidated else "companies"
        raise ValueError(
            f"Cannot screen {country} {kind} on {metric!r}: its inputs are not in the national open data. "
            f"Choose one of {', '.join(screen_metrics(country, consolidated=consolidated))}."
        )
    return get_ratio(metric, "consolidated" if consolidated else "statutory")


def screen(
    country: str,
    metric: str = "revenue",
    *,
    year: int | None = None,
    top: int = 50,
    consolidated: bool = False,
    ascending: bool = False,
    min_revenue: float | None = None,
    ee_client: AriregisterClient | None = None,
    lv_client: UrClient | None = None,
    ro_client: AnafClient | None = None,
    sector: str | None = None,
    since: int | None = None,
) -> pd.DataFrame:
    """Rank every company of a country by one figure or ratio of one fiscal year, or by its growth.

    Args:
        country: ``"EE"`` (Estonia), ``"LV"`` (Latvia) or ``"RO"`` (Romania): every company's
            accounts are open data there, listed or not. Romania's yearly files (about 90 MB) are
            downloaded on first use and cached.
        metric: A line item (``revenue``, ``net_income``, ``total_assets``...) or a ratio
            (``net_margin``, ``return_on_equity``, ``equity_ratio``...); see :func:`screen_metrics`.
        year: Fiscal year (by default the latest one most companies have filed for).
        top: Number of companies returned.
        consolidated: Rank groups by their consolidated figures instead of companies by their own.
        ascending: Smallest values first (largest losses for ``net_income``).
        min_revenue: Only companies whose revenue for the year is at least this amount (in the
            report's currency); companies that report no revenue are then left out. Useful with
            ratios, which tiny companies dominate otherwise.
        sector: Only companies whose activity code starts with these digits (NACE / CAEN:
            ``"29"`` motor vehicles, ``"47"`` retail, ``"6201"`` software); Romania only, whose
            data gives the code filed with each year's accounts.
        since: Rank by growth, in %, from this fiscal year to ``year``. Only for line items, and
            for companies whose revenue was at least ``min_revenue`` in both years (1 million by
            default here). Companies whose starting figure is zero or negative, or whose currency
            or length of fiscal year changed, are left out: their growth cannot be measured.

    Returns:
        A DataFrame with one row per company: ``rank``, ``company``, ``id`` (``EE:<code>`` or
        ``LV:<number>``, to pass to ``open_company``), ``fiscal_year``, ``period_end``, ``value``
        (full currency units, signed as in the statements; a fraction for a percentage ratio),
        ``currency``, ``concept`` (the element or column read, or the ratio's formula) and
        ``accounts`` (``company``, ``group`` or ``non-profit``). With ``since``, also
        ``start_year``, ``start_value``, ``change`` and ``change_pct`` (0.32 for +32%).

    Example:
        >>> screen("EE", "revenue", year=2024, top=10)  # doctest: +SKIP
        >>> screen("LV", "net_margin", min_revenue=10_000_000)  # doctest: +SKIP
        >>> screen("EE", "revenue", since=2019, min_revenue=50e6)  # doctest: +SKIP
    """
    country = country.upper().strip()
    if sector is not None:
        sector = sector.replace(".", "").strip()
        if not re.fullmatch(r"\d{1,4}", sector):
            raise ValueError(
                f"sector must be 1 to 4 digits of an activity code (NACE / CAEN), e.g. 29, not {sector!r}."
            )
        if country != "RO":
            raise ValueError(
                "Filtering by sector needs activity codes, which only the Romanian data (RO) carries."
            )
    ratio = _ratio(country, metric, consolidated)
    items = [_item(country, n) for n in (ratio.inputs if ratio else (metric,))]
    if top < 1:
        raise ValueError("top must be at least 1.")
    year = year if year is not None else default_year()
    if since is not None:
        if ratio is not None:
            raise ValueError(f"Growth is measured on a line item such as revenue, not on the ratio {metric}.")
        if since >= year:
            raise ValueError(f"since must be a year before {year}, not {since}.")
        min_revenue = GROWTH_MIN_REVENUE if min_revenue is None else min_revenue
    if min_revenue is not None and "revenue" not in {i.name for i in items}:
        items.append(_item(country, "revenue"))
    if country == "RO" and consolidated:
        raise ValueError("Romanian open data holds companies' own accounts only: no consolidated figures.")
    if country == "LV" and ratio is None and min_revenue is None:
        frame = _screen_lv(items[0], year, top, consolidated, ascending, lv_client or UrClient())
    else:

        def ranked(fiscal_year: int) -> pd.DataFrame:
            if country == "EE":
                table = _ee_table(items, fiscal_year, consolidated, ee_client or AriregisterClient())
            elif country == "RO":
                table = _ro_table(items, fiscal_year, ro_client or AnafClient(), sector)
            else:
                table = _lv_table(items, fiscal_year, consolidated, lv_client or UrClient(), min_revenue)
            return _rank_values(table, metric, ratio, min_revenue)

        frame = ranked(year) if since is None else _with_growth(ranked(since), ranked(year), since)
    order = "value" if since is None else "change_pct"
    frame = frame.sort_values([order, "id"], ascending=[ascending, True], kind="stable").head(top)
    frame = frame.reset_index(drop=True)
    if country == "LV" and "company" not in frame:
        frame.insert(0, "company", _lv_names(frame["id"], lv_client or UrClient()))
    if country == "RO":
        cuis = [str(i).removeprefix("RO:") for i in frame["id"]]
        names = (ro_client or AnafClient()).names(cuis)
        frame.insert(0, "company", [names.get(c, f"CUI {c}") for c in cuis])
    frame.insert(0, "rank", range(1, len(frame) + 1))
    return frame[SCREEN_COLUMNS if since is None else SCREEN_COLUMNS + GROWTH_COLUMNS]


def _with_growth(before: pd.DataFrame, after: pd.DataFrame, since: int) -> pd.DataFrame:
    """The companies present in both years whose growth can be measured, as ``growth()`` does."""
    start = before[["id", "value", "currency", "days"]]
    frame = after.merge(start, on="id", suffixes=("", "_start"), validate="one_to_one")
    unlike = (frame["days"] - frame["days_start"]).abs() > SAME_LENGTH  # unknown lengths compare
    kept = (frame["value_start"] > 0) & (frame["currency"] == frame["currency_start"]) & ~unlike
    frame = frame[kept]
    change = frame["value"] - frame["value_start"]
    return frame.assign(
        start_year=since,
        start_value=frame["value_start"],
        change=change,
        change_pct=change / frame["value_start"],
    )


def _length(start: Any, end: Any) -> float:
    """Days a fiscal year covers, NaN when its start is unknown."""
    if not start or not end:
        return math.nan
    return float((date.fromisoformat(str(end)[:10]) - date.fromisoformat(str(start)[:10])).days + 1)


def _rank_values(
    table: pd.DataFrame, metric: str, ratio: Ratio | None, min_revenue: float | None
) -> pd.DataFrame:
    """The value ranked, from a table with one ``v:<item>`` and ``c:<item>`` column per item."""
    if min_revenue is not None:
        table = table[table["v:revenue"] >= min_revenue]
    if ratio is None:
        value, concept = table[f"v:{metric}"], table[f"c:{metric}"]
    else:
        columns = [f"v:{n}" for n in ratio.inputs]
        value = pd.Series(
            [
                ratio.compute(dict(zip(ratio.inputs, row, strict=True)))
                for row in table[columns].itertuples(index=False)
            ],
            index=table.index,
            dtype=float,
        )
        concept = pd.Series(ratio.formula, index=table.index)
    frame = table.drop(columns=[c for c in table.columns if str(c).startswith(("v:", "c:"))])
    frame = frame.assign(value=value, concept=concept)
    frame = frame[np.isfinite(frame["value"].to_numpy(dtype=float))]
    return frame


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
            "start": pd.to_datetime(pd.Series(general["start"]), format="%d.%m.%Y", errors="coerce"),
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


def _ee_table(
    items: list[FrenchLineItem], year: int, consolidated: bool, client: AriregisterClient
) -> pd.DataFrame:
    """One row per company reporting at least one of the items, ``v:``/``c:`` columns per item."""
    reports = _ee_reports(client, year, consolidated)
    table: pd.DataFrame | None = None
    for item in items:
        values = _ee_values(client, reports, item, consolidated)
        values = values.rename(columns={"value": f"v:{item.name}", "concept": f"c:{item.name}"})
        table = values if table is None else table.merge(values, on="code", how="outer")
    assert table is not None
    columns = [c for c in table if c != "code"]
    if table.empty:
        return pd.DataFrame(
            columns=["company", "id", "fiscal_year", "period_end", "currency", "accounts", "days", *columns]
        )
    table = table.merge(reports, on="code")
    register = client._register()[["code", "name"]]
    register = register.assign(code=pd.to_numeric(register["code"], errors="coerce"))
    table = table.merge(register, on="code", how="left")
    code = table["code"].astype(np.int64).map(lambda c: f"{c:08d}")
    return pd.DataFrame(
        {
            "company": table["name"].fillna("registry code " + code).to_numpy(),
            "id": ("EE:" + code).to_numpy(),
            "fiscal_year": year,
            "period_end": table["end"].dt.date.to_numpy(),
            "currency": "EUR",
            "accounts": np.where(
                consolidated, "group", np.where(table["form"].isin(_EE_NON_PROFIT), "non-profit", "company")
            ),
            "days": ((table["end"] - table["start"]).dt.days + 1).to_numpy(dtype=float),
            **{c: table[c].to_numpy() for c in columns},
        }
    )


# -- Latvia: SQL on the open data portal ----------------------------------------------------------------

_LV_KIND = (
    "COALESCE(NULLIF(source_type, ''), CASE source_schema WHEN 'DokUGP2008v1' THEN 'UGP' "
    "WHEN 'DokUKGP2008v1' THEN 'UKGP' WHEN 'DokBNAGPv1' THEN 'BNAGP' WHEN 'DokBNAGPv3' THEN 'BNAGP' "
    "WHEN 'DokBNAGPv4' THEN 'BNAGP' END)"
)


_LV_PAGE = 32_000  # the portal returns at most 32,000 rows per query


def _lv_latest(year: int, consolidated: bool) -> str:
    """Subquery: one report per company, the latest filed for the fiscal year.

    Mirrors ``LatvianCompany.annual_accounts``: reports that cannot be dated or scaled are left
    out, the fiscal year is the closing date's year (January and February closings: the year
    before), and the latest report (closing date, then date added, then id) wins.
    """
    kinds = "('UKGP')" if consolidated else "('UGP', 'BNAGP')"
    scales = ", ".join(f"'{s}'" for s in SCALES)
    return (
        "(SELECT DISTINCT ON (regcode) * FROM ("
        "SELECT id, legal_entity_registration_number AS regcode, year_started_on, year_ended_on, "
        "created_at, currency, "
        f'rounded_to_nearest, {_LV_KIND} AS kind FROM "{REPORTS}" '
        f"WHERE year_ended_on >= '{year}-03-01' AND year_ended_on < '{year + 1}-03-01' "
        f"AND rounded_to_nearest IN ({scales}) AND currency IS NOT NULL AND currency <> ''"
        f") r WHERE kind IN {kinds} ORDER BY regcode, year_ended_on DESC, created_at DESC, id DESC) l"
    )


def _lv_column(item: FrenchLineItem) -> str:
    (line,) = item.layouts["lv"]
    if not line.code.isidentifier():
        raise ValueError(f"Unexpected Latvian column {line.code!r}")
    return line.code


def _lv_scaled(item: FrenchLineItem, alias: str) -> str:
    multiplier = " ".join(f"WHEN '{s}' THEN {m}" for s, (m, _) in SCALES.items())
    return f"{alias}.{_lv_column(item)} * CASE l.rounded_to_nearest {multiplier} END * {item.sign}"


def latvian_sql(item: FrenchLineItem, year: int, top: int, consolidated: bool, ascending: bool) -> str:
    """The SQL query ranking Latvian companies on one item (the database sorts and cuts)."""
    column = _lv_column(item)
    return (
        f"SELECT l.id, l.regcode, l.year_ended_on, l.currency, l.kind, {_lv_scaled(item, 't')} AS value "
        f'FROM {_lv_latest(year, consolidated)} JOIN "{TABLES[item.statement]}" t ON t.statement_id = l.id '
        f"WHERE t.{column} IS NOT NULL "
        f"ORDER BY value {'ASC' if ascending else 'DESC'}, l.regcode LIMIT {int(top)}"
    )


def latvian_table_sql(
    items: list[FrenchLineItem], year: int, consolidated: bool, offset: int, min_revenue: float | None = None
) -> str:
    """The SQL query reading several items of every Latvian company, one page at a time."""
    aliases = {kind: f"t{i}" for i, kind in enumerate(dict.fromkeys(i.statement for i in items))}
    values = ", ".join(f'{_lv_scaled(i, aliases[i.statement])} AS "{i.name}"' for i in items)
    joins = " ".join(f'JOIN "{TABLES[kind]}" {a} ON {a}.statement_id = l.id' for kind, a in aliases.items())
    where = ""
    if min_revenue is not None:
        revenue = next(i for i in items if i.name == "revenue")
        where = f"WHERE {_lv_scaled(revenue, aliases[revenue.statement])} >= {float(min_revenue)!r} "
    return (
        f"SELECT l.id, l.regcode, l.year_started_on, l.year_ended_on, l.currency, l.kind, {values} "
        f"FROM {_lv_latest(year, consolidated)} {joins} {where}"
        f"ORDER BY l.id LIMIT {_LV_PAGE} OFFSET {int(offset)}"
    )


_LV_ACCOUNTS = {"UKGP": "group", "BNAGP": "non-profit", "UGP": "company"}


def _lv_frame(rows: list[dict[str, Any]], year: int) -> pd.DataFrame:
    regcodes = [str(r["regcode"]).zfill(11) for r in rows]
    return pd.DataFrame(
        {
            "id": [f"LV:{c}" for c in regcodes],
            "fiscal_year": year,
            "period_end": [date.fromisoformat(str(r["year_ended_on"])[:10]) for r in rows],
            "currency": [str(r["currency"]) for r in rows],
            "accounts": [_LV_ACCOUNTS.get(str(r["kind"]), "company") for r in rows],
        },
        columns=["id", "fiscal_year", "period_end", "currency", "accounts"],
    )


def _screen_lv(
    item: FrenchLineItem, year: int, top: int, consolidated: bool, ascending: bool, client: UrClient
) -> pd.DataFrame:
    rows: list[dict[str, Any]] = client.sql(latvian_sql(item, year, top, consolidated, ascending))
    frame = _lv_frame(rows, year)
    frame["value"] = [float(r["value"]) + 0.0 for r in rows]
    frame["concept"] = f"lv:{_lv_column(item)}"
    return frame


def _lv_table(
    items: list[FrenchLineItem], year: int, consolidated: bool, client: UrClient, min_revenue: float | None
) -> pd.DataFrame:
    rows: list[dict[str, Any]] = []
    while True:
        logger.info("Reading Latvian annual reports of %s (%s read)…", year, len(rows))
        page = client.sql(latvian_table_sql(items, year, consolidated, len(rows), min_revenue))
        rows.extend(page)
        if len(page) < _LV_PAGE:
            break
    frame = _lv_frame(rows, year)
    frame["days"] = [_length(r.get("year_started_on"), r["year_ended_on"]) for r in rows]
    for item in items:
        frame[f"v:{item.name}"] = [
            math.nan if r[item.name] is None else float(r[item.name]) + 0.0 for r in rows
        ]
        frame[f"c:{item.name}"] = f"lv:{_lv_column(item)}"
    return frame


def _lv_names(ids: pd.Series, client: UrClient) -> list[str]:
    regcodes = [str(i).split(":", 1)[1] for i in ids]
    names = client.names(regcodes) if regcodes else {}
    return [names.get(c) or f"registration number {c}" for c in regcodes]


# -- Romania: ANAF's yearly bulk files --------------------------------------------------------------


def _ro_table(
    items: list[FrenchLineItem], year: int, client: AnafClient, sector: str | None = None
) -> pd.DataFrame:
    """One row per company reporting at least one of the items, ``v:``/``c:`` columns per item.

    An item made of several indicators (profit minus loss) adds those reported, as for a single
    company (:mod:`eurofin.romanian`).
    """
    data = client.bulk(year)
    if sector is not None:  # codes lose their leading zero in the files: 610 is 0610
        data = data[data["CAEN"].astype("string").str.zfill(4).str.startswith(sector).fillna(False)]
    present = pd.Series(False, index=data.index)
    columns: dict[str, Any] = {}
    for item in items:
        lines = item.layouts["ro"]
        reported = pd.concat([data[line.code].notna() for line in lines], axis=1)
        any_reported = reported.any(axis=1)
        total = sum(
            (data[line.code].fillna(0.0) * line.factor for line in lines), pd.Series(0.0, index=data.index)
        )
        columns[f"v:{item.name}"] = (total * item.sign + 0.0).where(any_reported)
        concept = pd.Series("", index=data.index)
        for i, line in enumerate(lines):
            text = ("-" if line.factor < 0 else "+") + f"ro:{line.code}"
            concept = concept + np.where(reported.iloc[:, i], text, "")
        columns[f"c:{item.name}"] = concept.str.removeprefix("+")
        present |= any_reported
    table = data.assign(**columns)[present]
    return pd.DataFrame(
        {
            "id": ("RO:" + table["CUI"].astype(str)).to_numpy(),
            "fiscal_year": year,
            "period_end": date(year, 12, 31),
            "currency": "RON",
            "accounts": "company",
            "days": math.nan,  # the yearly files do not say how long a fiscal year lasted
            **{c: table[c].to_numpy() for c in columns},
        }
    )
