"""Danish companies (reports filed with the Danish Business Authority), offline.

Fixtures (``scripts/make_danish_fixtures.py``) are real reports trimmed to the mapped concepts,
each checked by hand against the published annual report:

- Konica Minolta Business Solutions Denmark a/s (CVR 38635212), company accounts, years to
  31 March 2022 and 2023: 2022/23 report (PDF), page 18 "Income statement" and page 8
  "Financial highlights" (DKK thousands);
- LEGO A/S (CVR 54562519), consolidated IFRS from its ESEF instance, 2023 and 2024: 2024
  report as published (HTML), Statement of Profit or Loss, Financial Position, Cash Flow (mDKK);
- Iver C. Weilbach Holding A/S (CVR 43407309), Danish GAAP group, first consolidated in
  2025/26: 2025/26 report, "Hovedtal og nøgletal for koncernen" and income statement.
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
import eurofin.sources.cvr_search
import eurofin.sources.virk
from eurofin import CompanyNotFound, DanishCompany, NoFilingsFound
from eurofin.cache import DiskCache
from eurofin.cli import app
from eurofin.danish import parse_national_id
from eurofin.french import FrenchCompany, open_company
from eurofin.sources.virk import VirkClient, normalise_cvr, parse_instance

FIXTURES = Path(__file__).parent / "fixtures" / "virk"
CVR = "38635212"
LEGO = "54562519"
WEILBACH = "43407309"


class FakeVirk:
    """Serves the search response and the (gzipped, as the real service does) XBRL reports."""

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.searches: dict[str, object] = {}
        self.reports: dict[str, Path] = {}
        suffixes = {"AARSRAPPORT": "", "AARSRAPPORT_ESEF": "-esef"}
        for path in FIXTURES.glob("search-*.json"):
            cvr = path.stem.removeprefix("search-")
            search = json.loads(path.read_text(encoding="utf-8"))
            self.searches[cvr] = search
            for hit in search["hits"]["hits"]:
                source = hit["_source"]
                end = source["regnskab"]["regnskabsperiode"]["slutDato"].replace("-", "")
                for doc in source["dokumenter"]:
                    suffix = suffixes.get(doc["dokumentType"])
                    if doc["dokumentMimeType"] == "application/xml" and suffix is not None:
                        fixture = FIXTURES / f"{cvr}-{end}{suffix}.xml"
                        self.reports[httpx.URL(doc["dokumentUrl"]).path] = fixture

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if request.url.path.endswith("/_search"):
            cvr = request.url.params["q"].removeprefix("cvrNummer:")
            return httpx.Response(200, json=self.searches.get(cvr, {"hits": {"total": 0, "hits": []}}))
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


def test_parse_instance_standard_prefixes() -> None:
    # Weilbach's report calls the fsa namespace "e" and cmn "c": names come out standard.
    _, facts = parse_instance((FIXTURES / f"{WEILBACH}-20260430.xml").read_bytes())
    group = [f for f in facts if f.concept == "fsa:GrossProfitLoss" and f.dimensions]
    assert group and all(
        f.dimensions == {"cmn:ConsolidatedSoloDimension": "cmn:ConsolidatedMember"} for f in group
    )
    _, facts = parse_instance((FIXTURES / f"{LEGO}-20241231-esef.xml").read_bytes())
    assert any(f.concept == "ifrs-full:Revenue" and f.value == 74_325_000_000 for f in facts)


def test_statements_match_the_annual_report(fake: FakeVirk) -> None:
    company = DanishCompany(CVR)
    fin = company.financials()
    assert company.name == "Konica Minolta Business Solutions Denmark a/s"
    assert fin.accounts == "statutory"
    assert fin.basis == "statutory Danish GAAP accounts of the company itself"
    with pytest.raises(NoFilingsFound, match="no consolidated accounts"):
        company.financials(accounts="consolidated")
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


def test_unlisted_ifrs_group_from_its_esef_instance(fake: FakeVirk) -> None:
    lego = DanishCompany(LEGO)
    fin = lego.financials()
    assert lego.name == "LEGO A/S"
    assert fin.accounts == "consolidated" and fin.basis == "consolidated IFRS accounts (ESEF report)"
    income = fin.income_statement().to_df() / 1e6
    assert list(income.columns) == [2023, 2024]
    assert income.loc["revenue", 2024] == 74_325 and income.loc["revenue", 2023] == 65_914
    assert income.loc["cost_of_sales", 2024] == -23_570
    assert income.loc["gross_profit", 2024] == 50_755
    assert income.loc["operating_income", 2024] == 18_741 and income.loc["operating_income", 2023] == 17_108
    assert income.loc["finance_income", 2024] == 281
    assert income.loc["finance_costs", 2024] == -976
    assert income.loc["profit_before_tax", 2024] == 18_046
    assert income.loc["income_tax", 2024] == -4_254
    assert income.loc["net_income", 2024] == 13_792 and income.loc["net_income", 2023] == 13_109
    balance = fin.balance_sheet().to_df() / 1e6
    assert balance.loc["total_equity", 2024] == 41_771
    assert balance.loc["current_liabilities", 2024] == 20_595
    assert balance.loc["total_liabilities", 2024] == 26_920
    assert balance.loc["total_equity_and_liabilities", 2024] == 68_691
    assert balance.loc["total_equity_and_liabilities", 2023] == 58_856
    cash = fin.cash_flow().to_df() / 1e6
    assert cash.loc["operating_cash_flow", 2024] == 19_150 and cash.loc["operating_cash_flow", 2023] == 15_397
    assert cash.loc["capex_intangibles", 2024] == -143
    details = fin.income_statement().details
    assert set(details["concept"].str.split(":").str[0]) == {"ifrs-full"}
    ratios = fin.ratios().to_df()
    assert ratios.loc["net_margin", 2024] == pytest.approx(13_792 / 74_325)
    # The Danish GAAP instance of an IFRS reporter has no figures: statutory gives nothing.
    assert lego.financials(accounts="statutory").income_statement().to_df().empty


def test_danish_gaap_group_figures(fake: FakeVirk) -> None:
    weilbach = DanishCompany(WEILBACH)
    fin = weilbach.financials(years=2)
    assert fin.accounts == "consolidated" and fin.basis == "consolidated Danish GAAP accounts"
    income = fin.income_statement().to_df()
    assert income.loc["gross_result", 2026] == 51_451_344
    assert income.loc["net_income", 2026] == round(income.loc["net_income", 2026], 0)
    assert round(income.loc["net_income", 2026] / 1000) == -2_820
    assert round(income.loc["operating_income", 2026] / 1000) == -201
    balance = fin.balance_sheet().to_df()
    assert round(balance.loc["total_assets", 2026] / 1000) == 96_101
    assert round(balance.loc["total_equity", 2026] / 1000) == 67_069
    # 2024/25 was filed before the company had a group: no figures, and a note says why.
    assert 2025 not in income.columns or income[2025].isna().all()
    assert any("2025: the report tags no consolidated" in str(i) for i in fin.check())
    # Cash flow statement, as published ("Pengestrømsopgørelse", DKK): payments reported
    # positive in the XBRL are shown negative.
    cash = fin.cash_flow().to_df()
    assert cash.loc["operating_cash_flow", 2026] == 5_520_448
    assert cash.loc["capex_ppe", 2026] == -1_161_207
    assert cash.loc["investing_cash_flow", 2026] == 2_700_202
    assert cash.loc["dividends_paid", 2026] == -500_000
    assert cash.loc["financing_cash_flow", 2026] == -496_475
    assert cash.loc["net_change_in_cash_before_fx", 2026] == 7_724_175
    assert not [i for i in fin.check() if i.check == "sign"]
    # The parent company alone, on request.
    solo = weilbach.financials(years=2, accounts="statutory").income_statement().to_df()
    assert solo.loc["gross_result", 2026] == -107_803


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
    assert "may omit it" in result.output
    result = runner.invoke(app, ["items", "--source", "dk"], env={"COLUMNS": "160"})
    assert result.exit_code == 0 and "GrossProfitLoss" in result.output


def test_mcp_get_statement_and_items(fake: FakeVirk) -> None:
    from tests.test_mcp_server import call

    error, payload = call("get_statement", {"company": "DK:38635212", "statement": "income", "years": 2})
    assert not error, payload
    assert payload["cvr"] == CVR
    assert payload["accounts"] == "statutory Danish GAAP accounts of the company itself"
    revenue = next(i for i in payload["items"] if i["item"] == "revenue")
    assert revenue["values"]["2023"] == 339_288_000
    error, payload = call("list_line_items", {"source": "dk"})
    assert not error and any(i.get("fsa_concepts") == ["fsa:Assets"] for i in payload)


def test_cli_and_mcp_say_which_accounts(fake: FakeVirk) -> None:
    from tests.test_mcp_server import call

    result = CliRunner().invoke(
        app, ["show", f"DK:{LEGO}", "--statement", "cash-flow"], env={"COLUMNS": "120"}
    )
    assert result.exit_code == 0, result.output
    assert "consolidated IFRS" in result.output and "19,150" in result.output
    error, payload = call("get_statement", {"company": f"DK:{LEGO}", "statement": "cash_flow", "years": 2})
    assert not error, payload
    assert payload["accounts"] == "consolidated IFRS accounts (ESEF report)" and "note" not in payload
    error, payload = call("get_statement", {"company": f"DK:{CVR}", "statement": "cash_flow", "years": 2})
    assert not error and "may omit it" in payload["note"]


def _cvr_record(cvr: int, names: list[tuple[str, str | None]], status: str = "NORMAL") -> dict[str, object]:
    """A CVR register record in the historical format: the current entry has no end date."""
    return {
        "_source": {
            "Vrvirksomhed": {
                "cvrNummer": cvr,
                "navne": [
                    {"navn": n, "periode": {"gyldigFra": "2000-01-01", "gyldigTil": end}} for n, end in names
                ],
                "beliggenhedsadresse": [
                    {"postnummer": 7190, "postdistrikt": "Billund", "periode": {"gyldigTil": None}}
                ],
                "hovedbranche": [
                    {"branchetekst": "Fremstilling af spil og legetøj", "periode": {"gyldigTil": None}}
                ],
                "virksomhedsform": [{"kortBeskrivelse": "A/S", "periode": {"gyldigTil": None}}],
                "virksomhedsstatus": [{"status": status, "periode": {"gyldigTil": None}}],
            }
        }
    }


def test_danish_name_search(monkeypatch: pytest.MonkeyPatch) -> None:
    from eurofin.sources.cvr_search import CvrCredentialsMissing, DanishCompanySearch

    seen: list[httpx.Request] = []

    def register(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        hits = [
            _cvr_record(12345674, [("LEGO HOLDING ApS", None)], status="UNDER FRIVILLIG LIKVIDATION"),
            _cvr_record(int(LEGO), [("LEGO SYSTEM A/S", "1999-12-31"), ("LEGO A/S", None)]),
            _cvr_record(int(LEGO), [("LEGO A/S", None)]),  # the same company twice: one row
            {
                "_source": {
                    "Vrvirksomhed": {
                        "cvrNummer": 98765437,
                        "virksomhedMetadata": {
                            "nyesteNavn": {"navn": "LEGO SHOP ApS"},
                            "sammensatStatus": "Aktiv",
                            "nyesteBeliggenhedsadresse": {"postnummer": 1000, "postdistrikt": "København K"},
                        },
                    }
                }
            },
        ]
        return httpx.Response(200, json={"hits": {"hits": hits}})

    http = httpx.Client(transport=httpx.MockTransport(register))
    monkeypatch.setattr(eurofin.sources.cvr_search, "_MIN_INTERVAL", 0)
    monkeypatch.delenv("CVR_USERNAME", raising=False)
    monkeypatch.delenv("CVR_PASSWORD", raising=False)
    with pytest.raises(CvrCredentialsMissing, match="CVR_USERNAME"):
        DanishCompanySearch(http=http).search("lego")
    assert not seen  # nothing is sent without credentials

    found = DanishCompanySearch("me", "secret", http=http).search("lego", limit=5)
    assert [r["cvr"] for r in found] == [LEGO, "98765437", "12345674"]  # active first, exact name first
    assert found[0] == {
        "cvr": LEGO,
        "name": "LEGO A/S",
        "form": "A/S",
        "postcode": "7190",
        "city": "Billund",
        "industry": "Fremstilling af spil og legetøj",
        "status": "NORMAL",
    }
    assert found[1]["name"] == "LEGO SHOP ApS" and found[1]["status"] == "NORMAL"
    assert seen[0].headers["authorization"].startswith("Basic ")
    assert json.loads(seen[0].content)["query"]["match"]["Vrvirksomhed.navne.navn"]["query"] == "lego"


def test_danish_name_search_refused_and_cli_help(monkeypatch: pytest.MonkeyPatch) -> None:
    from eurofin import EurofinError
    from eurofin.sources.cvr_search import DanishCompanySearch

    http = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(401)))
    with pytest.raises(EurofinError, match="refused the credentials"):
        DanishCompanySearch("me", "wrong", http=http).search("lego")
    monkeypatch.delenv("CVR_USERNAME", raising=False)
    monkeypatch.delenv("CVR_PASSWORD", raising=False)
    result = CliRunner().invoke(app, ["search", "lego", "--source", "dk"], env={"COLUMNS": "200"})
    assert result.exit_code == 2 and "cvrselvbetjening@erst.dk" in result.output
