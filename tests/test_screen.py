"""Ranking every company of a country (Estonia: fixtures of the open data; Latvia: a recorded query)."""

from __future__ import annotations

import json
import math
from datetime import date
from pathlib import Path

import httpx
import pandas as pd
import pytest

import eurofin.screener
from eurofin import EstonianCompany, screen, screen_metrics
from eurofin.screener import GROWTH_COLUMNS, SCREEN_COLUMNS, default_year, latvian_sql
from eurofin.sources.ur import SQL_API, UrClient

from .test_estonian import HORTICOM, TALLINK, client_for

LV_FIXTURE = json.loads(
    (Path(__file__).parent / "fixtures" / "screen" / "lv_revenue_2024.json").read_text("utf-8")
)


def latvian_client(queries: list[str]) -> UrClient:
    def handler(request: httpx.Request) -> httpx.Response:
        if str(request.url).startswith(SQL_API):
            sql = request.url.params["sql"]
            queries.append(sql)
            records = LV_FIXTURE["net_margin_records"] if "OFFSET" in sql else LV_FIXTURE["records"]
            if "OFFSET 0" not in sql and "OFFSET" in sql:
                records = []
            return httpx.Response(200, json={"success": True, "result": {"records": records}})
        return httpx.Response(200, json={"success": True, "result": {"records": LV_FIXTURE["register"]}})

    return UrClient(http=httpx.Client(transport=httpx.MockTransport(handler)))


def test_estonian_companies_ranked_like_their_own_accounts(tmp_path: Path) -> None:
    client = client_for(tmp_path)
    ranked = screen("EE", "revenue", year=2024, ee_client=client)
    assert list(ranked.columns) == SCREEN_COLUMNS
    assert ranked["id"].tolist() == [f"EE:{TALLINK}", f"EE:{HORTICOM}"]
    assert ranked["rank"].tolist() == [1, 2]
    horticom = ranked.iloc[1]
    assert horticom["company"] == "Horticom OÜ" and horticom["value"] == 10_489_884
    assert horticom["concept"] == "ee:Revenue" and horticom["accounts"] == "company"
    assert horticom["period_end"] == date(2024, 7, 31) and horticom["currency"] == "EUR"
    # Every value is the one the company's own statements give.
    for row in ranked.itertuples():
        company = EstonianCompany(row.id.split(":")[1], client=client)
        own = company.financials(start=2024, end=2024).income_statement().to_df()
        assert own.loc["revenue", 2024] == row.value


def test_estonian_groups_and_sums(tmp_path: Path) -> None:
    client = client_for(tmp_path)
    groups = screen("EE", "revenue", year=2024, consolidated=True, ee_client=client)
    assert groups["value"].tolist() == [785_822_000, 13_410_453]
    assert groups["concept"].tolist() == ["ee:pdf:Müügitulu Konsolideeritud", "ee:RevenueConsolidated"]
    assert set(groups["accounts"]) == {"group"}
    liabilities = screen("EE", "total_liabilities", year=2024, consolidated=True, ee_client=client)
    # Tallink files a PDF: no liabilities in the open data, so it is not ranked rather than zero.
    assert liabilities["id"].tolist() == [f"EE:{HORTICOM}"]
    own = EstonianCompany(HORTICOM, client=client).financials(start=2024, end=2024, consolidated=True)
    assert (
        liabilities["value"].iloc[0]
        == own.balance_sheet().to_df().loc["total_liabilities", 2024]
        == 2_643_315
    )
    assert (
        liabilities["concept"].iloc[0]
        == "ee:NonCurrentLiabilitiesConsolidated+ee:CurrentLiabilitiesConsolidated"
    )


def test_ascending_and_top(tmp_path: Path) -> None:
    client = client_for(tmp_path)
    smallest = screen("EE", "revenue", year=2024, ascending=True, top=1, ee_client=client)
    assert smallest["id"].tolist() == [f"EE:{HORTICOM}"]
    assert screen("EE", "revenue", year=2030, ee_client=client).empty


def test_latvian_companies(monkeypatch: pytest.MonkeyPatch) -> None:
    queries: list[str] = []
    ranked = screen("lv", "revenue", year=2024, top=3, lv_client=latvian_client(queries))
    assert ranked["company"].tolist() == [
        'SIA "RIMI LATVIA"',
        '"MAXIMA Latvija" SIA',
        'Akciju sabiedrība "Latvenergo"',
    ]
    # Latvenergo reports in thousands: scaled, like LatvianCompany("40003032949").financials().
    assert ranked["value"].tolist() == [1_125_625_901, 1_101_650_345, 1_057_016_000]
    assert ranked["id"].iloc[2] == "LV:40003032949" and ranked["concept"].iloc[0] == "lv:net_turnover"
    assert "LIMIT 3" in queries[0] and "'2024-03-01'" in queries[0] and "('UGP', 'BNAGP')" in queries[0]


def test_latvian_query() -> None:
    item = eurofin.screener._item("LV", "income_tax")
    sql = latvian_sql(item, 2023, 10, True, True)
    assert (
        "t.provision_for_income_taxes * CASE l.rounded_to_nearest WHEN 'ONES' THEN 1 "
        "WHEN 'THOUSANDS' THEN 1000 END * -1" in sql
    )
    assert "('UKGP')" in sql and "ORDER BY value ASC" in sql
    assert "year_ended_on >= '2023-03-01' AND year_ended_on < '2024-03-01'" in sql
    assert "ORDER BY regcode, year_ended_on DESC, created_at DESC, id DESC" in sql  # the latest report wins


def test_errors() -> None:
    with pytest.raises(ValueError, match="EE, LV"):
        screen("FR")
    with pytest.raises(ValueError, match="choose one of"):
        screen("LV", "operating_income")  # Latvian reports have no operating profit line
    with pytest.raises(ValueError, match="top"):
        screen("EE", top=0)
    assert "operating_income" in screen_metrics("ee") and "operating_income" not in screen_metrics("LV")
    assert default_year(date(2026, 7, 1)) == 2025 and default_year(date(2026, 6, 30)) == 2024


def test_cli_and_mcp(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from typer.testing import CliRunner

    from eurofin.cli import app

    from .test_mcp_server import call

    client = client_for(tmp_path)
    monkeypatch.setattr(eurofin.screener, "AriregisterClient", lambda: client)
    queries: list[str] = []
    monkeypatch.setattr(eurofin.screener, "UrClient", lambda: latvian_client(queries))
    output = tmp_path / "ee.csv"
    result = CliRunner().invoke(
        app, ["screen", "EE", "-y", "2024", "--consolidated", "-o", str(output)], env={"COLUMNS": "200"}
    )
    assert result.exit_code == 0, result.output
    assert "785,822,000" in result.output and "EE:10003666" in result.output
    assert output.read_text(encoding="utf-8").splitlines()[0] == ",".join(SCREEN_COLUMNS)
    empty = CliRunner().invoke(app, ["screen", "EE", "-y", "2030"])
    assert empty.exit_code == 1
    error, rows = call("screen_companies", {"country": "LV", "top": 3, "year": 2024})
    assert not error, rows
    assert rows[0]["id"] == "LV:40003053029" and rows[0]["period_end"] == "2024-12-31"
    assert rows[2]["value"] == 1_057_016_000


def test_ratios_computed_like_the_companies_own(tmp_path: Path) -> None:
    client = client_for(tmp_path)
    margins = screen("EE", "net_margin", year=2024, ee_client=client)
    # Tallink's company report is a PDF without net income: it cannot be ranked on a margin.
    assert margins["id"].tolist() == [f"EE:{HORTICOM}"]
    own = EstonianCompany(HORTICOM, client=client).financials(start=2024, end=2024).ratios().to_df()
    assert margins["value"].iloc[0] == own.loc["net_margin", 2024]
    assert margins["concept"].iloc[0] == "net_income / revenue"
    assert screen("EE", "net_margin", year=2024, min_revenue=20e6, ee_client=client).empty
    groups = screen("EE", "revenue", year=2024, consolidated=True, min_revenue=20e6, ee_client=client)
    assert groups["id"].tolist() == [f"EE:{TALLINK}"]


def test_latvian_ratios_and_minimum_revenue(monkeypatch: pytest.MonkeyPatch) -> None:
    queries: list[str] = []
    ranked = screen("LV", "net_margin", year=2024, min_revenue=1e9, lv_client=latvian_client(queries))
    assert ranked["id"].tolist() == ["LV:40003032949", "LV:40003520643", "LV:40003053029"]
    # The same values as LatvianCompany(...).financials().ratios() (Latvenergo in EUR thousands).
    assert ranked["value"].tolist() == [
        265_575_000 / 1_057_016_000,
        50_774_566 / 1_101_650_345,
        38_115_412 / 1_125_625_901,
    ]
    assert ranked["company"].iloc[0] == 'Akciju sabiedrība "Latvenergo"'
    assert ">= 1000000000.0" in queries[0] and "OFFSET 0" in queries[0]
    assert len([q for q in queries if "OFFSET" in q]) == 1  # one page: fewer rows than a page
    monkeypatch.setattr(eurofin.screener, "_LV_PAGE", 3)  # a full page: the next one is read
    queries.clear()
    screen("LV", "net_margin", year=2024, min_revenue=1e9, lv_client=latvian_client(queries))
    assert [q.rsplit("OFFSET ", 1)[1] for q in queries if "OFFSET" in q] == ["0", "3"]


def test_ratio_errors() -> None:
    assert "net_margin" in screen_metrics("EE") and "return_on_equity" in screen_metrics("LV")
    with pytest.raises(ValueError, match="inputs are not in the national open data"):
        screen("EE", "return_on_equity", consolidated=True)  # needs equity attributable to the parent
    with pytest.raises(ValueError, match="inputs are not in the national open data"):
        screen("LV", "interest_cover")


def growth_table(year: int, rows: dict[str, tuple[float, float, str, float]]) -> pd.DataFrame:
    """One year of a register: revenue, net income, currency and days covered, by company."""
    revenue, income, currency, days = zip(*rows.values(), strict=True)
    return pd.DataFrame(
        {
            "company": [f"Company {i}" for i in rows],
            "id": [f"EE:{i}" for i in rows],
            "fiscal_year": year,
            "period_end": date(year, 12, 31),
            "currency": currency,
            "accounts": "company",
            "days": days,
            "v:revenue": revenue,
            "c:revenue": "ee:Revenue",
            "v:net_income": income,
            "c:net_income": "ee:TotalProfitLoss",
        }
    )


def test_ranked_by_growth(monkeypatch: pytest.MonkeyPatch) -> None:
    from typer.testing import CliRunner

    from eurofin.cli import app

    from .test_mcp_server import call

    tables = {
        2019: growth_table(
            2019,
            {
                "1": (471_176_000, 14e6, "EUR", 365),
                "2": (2e6, -1e6, "EUR", 365),
                "3": (1.5e6, 1e5, "EUR", 150),  # started during the year
                "4": (9e5, 1e5, "EUR", 365),  # too small then
                "5": (3e6, 1e5, "LVL", 365),
                "6": (4e6, 1e5, "EUR", math.nan),
            },
        ),
        2025: growth_table(
            2025,
            {
                "1": (622_002_000, 10e6, "EUR", 365),
                "2": (30e6, 2e6, "EUR", 366),
                "3": (9e6, 1e6, "EUR", 365),
                "4": (9e6, 1e6, "EUR", 365),
                "5": (9e6, 1e6, "EUR", 365),
                "6": (3e6, 1e6, "EUR", 365),
                "7": (9e6, 1e6, "EUR", 365),  # no accounts in 2019
            },
        ),
    }
    monkeypatch.setattr(eurofin.screener, "_ee_table", lambda items, year, *args: tables[year])

    grown = screen("EE", year=2025, since=2019)
    assert list(grown.columns) == SCREEN_COLUMNS + GROWTH_COLUMNS
    assert grown["id"].tolist() == ["EE:2", "EE:1", "EE:6"] and grown["rank"].tolist() == [1, 2, 3]
    selver = grown.iloc[1]
    assert (selver["start_value"], selver["value"], selver["change"]) == (
        471_176_000,
        622_002_000,
        150_826_000,
    )
    assert selver["change_pct"] == pytest.approx(0.3201, abs=1e-4) and selver["start_year"] == 2019
    assert screen("EE", year=2025, since=2019, ascending=True, top=1)["id"].tolist() == ["EE:6"]
    large = screen("EE", year=2025, since=2019, min_revenue=50e6)
    assert large["id"].tolist() == ["EE:1"]
    # A loss at the start has no growth in %.
    assert screen("EE", "net_income", year=2025, since=2019)["id"].tolist() == ["EE:6", "EE:1"]

    result = CliRunner().invoke(
        app, ["screen", "EE", "-y", "2025", "--since", "2019"], env={"COLUMNS": "200"}
    )
    assert result.exit_code == 0, result.output
    text = " ".join(result.output.split())
    assert "growth of revenue from 2019 to 2025 (EUR)" in text and "1,000,000 in both years" in text
    assert (
        "+32.0%" in text and "×15" in text and "+150,826,000" in text and "not adjusted for inflation" in text
    )
    error, rows = call("screen_companies", {"country": "EE", "year": 2025, "since": 2019, "top": 1})
    assert not error and rows[0]["change_pct"] == 14.0 and rows[0]["start_year"] == 2019

    with pytest.raises(ValueError, match="before 2025"):
        screen("EE", year=2025, since=2025)
    with pytest.raises(ValueError, match="not on the ratio net_margin"):
        screen("EE", "net_margin", year=2025, since=2019)
