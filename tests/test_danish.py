"""Danish companies (reports filed with the Danish Business Authority), offline.

The fixtures are the two real XBRL reports of Konica Minolta Business Solutions Denmark a/s
(CVR 38635212) for the years ending 31 March 2022 and 2023, trimmed to the mapped concepts.
Values checked by hand against the 2022/23 annual report (PDF, page 18 "Income statement",
page 8 "Financial highlights"; DKK thousands).
"""

from __future__ import annotations

import gzip
import json
from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest
from typer.testing import CliRunner

import eurofin.danish
import eurofin.sources.virk
from eurofin import CompanyNotFound, DanishCompany, NoFilingsFound
from eurofin.cache import DiskCache
from eurofin.cli import app
from eurofin.danish import parse_national_id
from eurofin.french import FrenchCompany, open_company
from eurofin.sources.virk import VirkClient, normalise_cvr, parse_instance

FIXTURES = Path(__file__).parent / "fixtures" / "virk"
CVR = "38635212"


class FakeVirk:
    """Serves the search response and the (gzipped, as the real service does) XBRL reports."""

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        search = json.loads((FIXTURES / f"search-{CVR}.json").read_text(encoding="utf-8"))
        self.reports = {}
        for hit in search["hits"]["hits"]:
            source = hit["_source"]
            end = source["regnskab"]["regnskabsperiode"]["slutDato"].replace("-", "")
            for doc in source["dokumenter"]:
                if doc["dokumentMimeType"] == "application/xml":
                    self.reports[httpx.URL(doc["dokumentUrl"]).path] = FIXTURES / f"{CVR}-{end}.xml"
        self.search = search

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if request.url.path.endswith("/_search"):
            if request.url.params["q"] == f"cvrNummer:{CVR}":
                return httpx.Response(200, json=self.search)
            return httpx.Response(200, json={"hits": {"total": 0, "hits": []}})
        path = self.reports.get(request.url.path)
        if path is None:
            return httpx.Response(404)
        return httpx.Response(200, content=gzip.compress(path.read_bytes()))


@pytest.fixture
def fake(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[FakeVirk]:
    fake = FakeVirk()
    monkeypatch.setattr(eurofin.sources.virk, "_MIN_INTERVAL", 0)

    def client() -> VirkClient:
        return VirkClient(cache=DiskCache(tmp_path), http=httpx.Client(transport=httpx.MockTransport(fake)))

    monkeypatch.setattr(eurofin.danish, "VirkClient", client)
    yield fake


def test_cvr_and_lookup_syntax() -> None:
    assert normalise_cvr("38 63 52 12") == CVR
    assert normalise_cvr("DK38635212") == CVR
    with pytest.raises(ValueError):
        normalise_cvr("3863521")
    with pytest.raises(ValueError, match="check digit"):
        normalise_cvr("38635213")
    assert parse_national_id("DK:38635212") == ("DK", CVR)
    assert parse_national_id("dk: 38 63 52 12") == ("DK", CVR)
    assert parse_national_id(CVR, "DK") == ("DK", CVR)
    assert parse_national_id("FR:552081317") == ("FR", "552081317")
    # A bare number without a country is never Danish: 9 digits stay a SIREN elsewhere.
    assert parse_national_id(CVR) is None
    assert parse_national_id("Vinci", "DK") is None
    assert parse_national_id("XX:12345678") is None  # unsupported country: a name search
    with pytest.raises(ValueError, match="says DK"):
        parse_national_id("DK:38635212", "FR")
    with pytest.raises(ValueError, match="CVR"):
        parse_national_id("DK:1234")


def test_open_company_routes_by_country(fake: FakeVirk) -> None:
    assert isinstance(open_company("DK:38635212"), DanishCompany)
    assert isinstance(open_company(CVR, country="DK"), DanishCompany)
    assert isinstance(open_company(CVR, source="dk"), DanishCompany)
    assert isinstance(open_company("552081317"), FrenchCompany)
    assert isinstance(open_company("FR:552 081 317"), FrenchCompany)
    assert not fake.requests  # nothing is downloaded until figures are asked for


def test_parse_instance_keeps_concepts_units_and_dimensions() -> None:
    name, facts = parse_instance((FIXTURES / f"{CVR}-20230331.xml").read_bytes())
    assert name == "Konica Minolta Business Solutions Denmark a/s"
    revenue = [f for f in facts if f.concept == "fsa:Revenue" and not f.dimensions]
    assert {(f.period_end.isoformat(), f.value) for f in revenue} >= {
        ("2023-03-31", 339_288_000),
        ("2022-03-31", 262_728_000),
    }
    assert all(f.unit == "iso4217:DKK" and f.decimals == -3 for f in revenue)
    assert any(f.dimensions for f in facts)  # key figures of earlier years are dimensional


def test_statements_match_the_annual_report(fake: FakeVirk) -> None:
    company = DanishCompany(CVR)
    fin = company.financials()
    assert company.name == "Konica Minolta Business Solutions Denmark a/s"
    assert fin.accounts == "statutory"
    income = fin.income_statement().to_df()
    assert list(income.columns) == [2022, 2023]
    assert income.loc["revenue", 2023] == 339_288_000
    assert income.loc["revenue", 2022] == 262_728_000
    assert income.loc["gross_result", 2023] == 115_016_000
    assert income.loc["employee_expenses", 2023] == -110_238_000  # reported positive: flipped
    assert income.loc["depreciation_amortisation", 2023] == -9_387_000
    assert income.loc["operating_income", 2023] == -4_609_000
    assert income.loc["finance_income", 2023] == 281_000
    assert income.loc["finance_costs", 2023] == -376_000
    assert income.loc["profit_before_tax", 2023] == -4_704_000
    assert income.loc["income_tax", 2023] == 0
    assert income.loc["net_income", 2023] == -4_704_000
    assert income.loc["net_income", 2022] == 4_414_000

    balance = fin.balance_sheet()
    df = balance.to_df()
    assert df.loc["total_assets", 2023] == 221_452_000
    assert df.loc["total_assets", 2022] == 179_557_000
    assert df.loc["total_equity", 2023] == 23_168_000
    assert df.loc["non_current_assets", 2023] == 51_447_000
    assert df.loc["current_assets", 2023] == 170_005_000
    assert df.loc["current_liabilities", 2023] == 198_284_000
    assert df.loc["total_equity_and_liabilities", 2023] == 221_452_000
    assert balance.currencies == ["DKK"]
    detail = balance.details.query("item == 'total_assets' and fiscal_year == 2023").iloc[0]
    assert detail["concept"] == "fsa:Assets" and detail["unit"] == "iso4217:DKK"
    assert fin.cash_flow().to_df().empty


def test_ratios_history_and_cache(fake: FakeVirk) -> None:
    company = DanishCompany(CVR)
    ratios = company.financials().ratios().to_df()
    assert ratios.loc["net_margin", 2023] == pytest.approx(-4_704 / 339_288)
    assert "gross_margin" not in ratios.index  # Danish gross result is not IFRS gross profit
    history = company.facts("revenue")
    assert history["value"].to_dict() == {2022: 262_728_000, 2023: 339_288_000}
    downloads = len(fake.requests)
    DanishCompany(CVR).financials().income_statement()
    assert len(fake.requests) == downloads + 1  # the listing again, the reports from the cache


def test_errors(fake: FakeVirk) -> None:
    with pytest.raises(NoFilingsFound, match="2013"):
        DanishCompany(CVR).financials(start=2010, end=2012)
    with pytest.raises(CompanyNotFound):
        DanishCompany("10000009").financials()  # valid, unknown


def test_cli_show_and_items(fake: FakeVirk) -> None:
    runner = CliRunner()
    result = runner.invoke(app, ["show", "DK:38635212", "--statement", "income"], env={"COLUMNS": "120"})
    assert result.exit_code == 0, result.output
    assert "Konica Minolta" in result.output and "339" in result.output and "DKK" in result.output
    result = runner.invoke(app, ["show", CVR, "--country", "DK", "--statement", "cash-flow"])
    assert "not mapped yet" in result.output
    result = runner.invoke(app, ["items", "--source", "dk"], env={"COLUMNS": "160"})
    assert result.exit_code == 0 and "GrossProfitLoss" in result.output
    result = runner.invoke(app, ["search", "konica", "--source", "dk"])
    assert result.exit_code == 2 and "CVR" in result.output


def test_mcp_get_statement_and_items(fake: FakeVirk) -> None:
    from tests.test_mcp_server import call

    error, payload = call("get_statement", {"company": "DK:38635212", "statement": "income", "years": 2})
    assert not error, payload
    assert payload["cvr"] == CVR and payload["accounts"] == "Danish GAAP statutory accounts"
    revenue = next(i for i in payload["items"] if i["item"] == "revenue")
    assert revenue["values"]["2023"] == 339_288_000
    error, payload = call("list_line_items", {"source": "dk"})
    assert not error and any(i.get("fsa_concepts") == ["fsa:Assets"] for i in payload)
