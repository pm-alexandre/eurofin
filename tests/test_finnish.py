"""Finnish companies (statements filed digitally with the Finnish Trade Register), offline.

Fixtures (``scripts/make_finnish_fixtures.py``) are real statements from the PRH open data,
trimmed to the mapped accounting codes: Suomen ympäristöopisto SYKLI Oy (Business ID
0681365-1), years 2023 to 2025. Its 2023 and 2024 statements report expenses negative, its
2025 statement reports them as positive costs. Revenue and operating profit (EUR thousands:
4,199 / 16, 4,388 / 49, 4,662 / 7) match the figures published independently by Asiakastieto
(asiakastieto.fi, "Taloustiedot" page of the company); every year adds up (revenue and other
operating income less expenses give the operating profit, plus financial items the profit
before taxes, and equity plus liabilities the balance sheet total).
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from datetime import date
from pathlib import Path

import httpx
import pytest
from typer.testing import CliRunner

import eurofin.cli
import eurofin.finnish
import eurofin.mcp_server
import eurofin.sources.prh
from eurofin import CompanyNotFound, FinnishCompany, NoFilingsFound
from eurofin.cache import DiskCache
from eurofin.cli import app
from eurofin.danish import parse_national_id
from eurofin.filing import Fact
from eurofin.french import open_company
from eurofin.sources.prh import PrhClient, cost_convention, normalise_business_id, parse_instance

FIXTURES = Path(__file__).parent / "fixtures" / "prh"
SYKLI = "0681365-1"


class FakePrh:
    """Serves the listing, the statements and the name search from the fixtures."""

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        params = request.url.params
        if request.url.path.endswith("/financials"):
            path = FIXTURES / f"financials-{params['businessId']}.json"
            if not path.exists() or params.get("page", "1") != "1":
                return httpx.Response(200, json={"totalResults": 0, "financials": []})
            return httpx.Response(200, content=path.read_bytes())
        if request.url.path.endswith("/financial"):
            path = FIXTURES / f"{params['businessId']}-{params['financialDate'].replace('-', '')}.xml"
            return httpx.Response(200, content=path.read_bytes()) if path.exists() else httpx.Response(404)
        if request.url.path.endswith("/companies"):
            path = FIXTURES / f"ytj-{params['name'].lower()}.json"
            empty = {"totalResults": 0, "companies": []}
            return (
                httpx.Response(200, content=path.read_bytes())
                if path.exists()
                else httpx.Response(200, json=empty)
            )
        return httpx.Response(404)


@pytest.fixture
def fake(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[FakePrh]:
    fake = FakePrh()
    monkeypatch.setattr(eurofin.sources.prh, "_MIN_INTERVAL", 0)

    def client() -> PrhClient:
        return PrhClient(cache=DiskCache(tmp_path), http=httpx.Client(transport=httpx.MockTransport(fake)))

    monkeypatch.setattr(eurofin.finnish, "PrhClient", client)
    monkeypatch.setattr(eurofin.cli, "PrhClient", client)
    monkeypatch.setattr(eurofin.mcp_server, "PrhClient", client)
    yield fake


def test_business_id_and_lookup_syntax() -> None:
    assert normalise_business_id("0681365-1") == SYKLI
    assert normalise_business_id("06813651") == SYKLI
    assert normalise_business_id("FI06813651") == SYKLI  # the VAT number form
    assert normalise_business_id("0112038-9") == "0112038-9"
    with pytest.raises(ValueError, match="check digit"):
        normalise_business_id("0681365-2")
    with pytest.raises(ValueError, match="Business ID"):
        normalise_business_id("681365-1")
    assert parse_national_id("FI:0681365-1") == ("FI", SYKLI)
    assert parse_national_id(SYKLI, "FI") == ("FI", SYKLI)
    assert parse_national_id(SYKLI) is None  # never guessed without a country
    with pytest.raises(ValueError, match="says FI"):
        parse_national_id("FI:0681365-1", "DK")


def test_open_company_routes_to_finland(fake: FakePrh) -> None:
    assert isinstance(open_company("FI:0681365-1"), FinnishCompany)
    assert isinstance(open_company(SYKLI, country="FI"), FinnishCompany)
    assert isinstance(open_company(SYKLI, source="fi"), FinnishCompany)


def test_parse_instance_names_facts_by_accounting_code() -> None:
    name, facts = parse_instance((FIXTURES / f"{SYKLI}-20241231.xml").read_bytes())
    assert name == "Suomen ympäristöopisto SYKLI Oy"
    main = {f.concept: f for f in facts if not f.dimensions}
    revenue = main["fi_MC:x673"]
    assert revenue.value == 4_387_821.51 and revenue.unit == "iso4217:EUR" and revenue.decimals == 2
    # Amounts for the year are dated at closing in the instance: they get the financial year.
    assert (revenue.period_start, revenue.period_end) == (date(2024, 1, 1), date(2024, 12, 31))
    assert main["fi_MC:x360"].is_instant and main["fi_MC:x360"].value == 3_381_511.22
    # No prior-year comparative is taken as this year's figure.
    assert all(f.period_end == date(2024, 12, 31) for f in main.values())


def test_cost_convention_is_read_from_each_statement() -> None:
    conventions = {
        year: cost_convention(parse_instance((FIXTURES / f"{SYKLI}-{year}1231.xml").read_bytes())[1])
        for year in (2023, 2024, 2025)
    }
    assert conventions == {2023: "negative", 2024: "negative", 2025: "positive"}

    def fact(code: str, value: float) -> Fact:
        return Fact(f"fi_MC:{code}", float(value), "iso4217:EUR", 2, date(2024, 1, 1), date(2024, 12, 31))

    # Revenue 100, staff 30, operating profit 70: costs reported positive.
    assert cost_convention([fact("x673", 100), fact("x5", 30), fact("x689", 70)]) == "positive"
    assert cost_convention([fact("x673", 100), fact("x5", -30), fact("x689", 70)]) == "negative"
    # Subtotals that fit neither convention: unknown, never guessed.
    assert cost_convention([fact("x673", 100), fact("x5", 30), fact("x689", 50)]) is None


def test_statements_in_both_conventions(fake: FakePrh) -> None:
    fin = FinnishCompany(SYKLI).financials()
    assert (
        fin.accounts == "statutory" and fin.basis == "statutory Finnish GAAP accounts of the company itself"
    )
    income = fin.income_statement().to_df()
    assert list(income.columns) == [2023, 2024, 2025]
    assert income.loc["revenue"].tolist() == [4_199_061.21, 4_387_821.51, 4_662_305.43]
    # Expenses are negative every year, whatever the statement's own convention.
    assert income.loc["employee_expenses"].tolist() == [-2_912_929.26, -3_142_177.61, -3_347_551.13]
    assert income.loc["other_operating_expenses", 2025] == -994_331.03
    assert income.loc["operating_income"].tolist() == [15_691.48, 49_243.32, 6_542.92]
    assert income.loc["net_finance_items"].tolist() == [39_734.13, -61_162.91, -135.98]
    assert income.loc["net_income"].tolist() == [54_754.92, -11_919.59, 6_406.94]
    details = fin.income_statement().details.set_index(["item", "fiscal_year"])
    assert details.loc[("employee_expenses", 2025), "xbrl_value"] == 3_347_551.13  # as reported
    assert details.loc[("employee_expenses", 2025), "sign"] == -1
    assert details.loc[("employee_expenses", 2024), "sign"] == 1
    assert details.loc[("revenue", 2025), "concept"] == "fi_MC:x673"
    for year in income.columns:
        operating = income[year].reindex(
            [
                "revenue",
                "other_operating_income",
                "materials_and_services",
                "employee_expenses",
                "depreciation_amortisation",
                "other_operating_expenses",
            ]
        )
        assert operating.sum() == pytest.approx(income.loc["operating_income", year], abs=1)
    balance = fin.balance_sheet().to_df()
    assert balance.loc["total_assets"].tolist() == [2_467_456.78, 3_381_511.22, 3_040_499.33]
    assert balance.loc["total_equity", 2025] + balance.loc["total_liabilities", 2025] == pytest.approx(
        balance.loc["total_equity_and_liabilities", 2025]
    )
    assert fin.cash_flow().to_df().empty
    assert not fin.check()


def test_ratios_history_and_cache(fake: FakePrh) -> None:
    company = FinnishCompany(SYKLI)
    ratios = company.financials().ratios().to_df()
    assert ratios.loc["operating_margin", 2024] == pytest.approx(49_243.32 / 4_387_821.51)
    history = company.facts("revenue")
    assert history["value"].to_dict() == {2023: 4_199_061.21, 2024: 4_387_821.51, 2025: 4_662_305.43}
    downloads = len(fake.requests)
    FinnishCompany(SYKLI).financials().income_statement()
    assert len(fake.requests) == downloads + 1  # the listing again, the statements from the cache


def test_errors(fake: FakePrh) -> None:
    with pytest.raises(NoFilingsFound, match="2021"):
        FinnishCompany(SYKLI).financials(start=2015, end=2018)
    with pytest.raises(CompanyNotFound, match="digitally"):
        FinnishCompany("0112038-9").financials()  # valid, not in the fixtures


def test_name_search(fake: FakePrh) -> None:
    found = PrhClient(http=httpx.Client(transport=httpx.MockTransport(fake))).search("sykli")
    assert found == [
        {
            "business_id": SYKLI,
            "name": "Suomen ympäristöopisto SYKLI Oy",
            "form": found[0]["form"],
            "postcode": found[0]["postcode"],
            "city": found[0]["city"],
            "industry": found[0]["industry"],
            "status": "active",
        }
    ]
    assert found[0]["form"] == "Limited company" and found[0]["city"] == "Riihimäki"


def test_cli_show_items_and_search(fake: FakePrh) -> None:
    runner = CliRunner()
    result = runner.invoke(app, ["show", "FI:0681365-1", "--statement", "income"], env={"COLUMNS": "120"})
    assert result.exit_code == 0, result.output
    assert "SYKLI" in result.output and "4,662" in result.output and "-3,348" in result.output
    assert "statutory Finnish GAAP" in result.output
    result = runner.invoke(
        app, ["show", SYKLI, "--country", "FI", "--statement", "cash-flow"], env={"COLUMNS": "200"}
    )
    assert "no cash flow statement" in result.output
    result = runner.invoke(app, ["items", "--source", "fi"], env={"COLUMNS": "160"})
    assert result.exit_code == 0 and "x673" in result.output
    result = runner.invoke(app, ["search", "sykli", "--source", "fi"], env={"COLUMNS": "200"})
    assert result.exit_code == 0 and "FI:0681365-1" in result.output


def test_mcp_get_statement_search_and_items(fake: FakePrh) -> None:
    from tests.test_mcp_server import call

    error, payload = call("get_statement", {"company": "FI:0681365-1", "statement": "income", "years": 3})
    assert not error, payload
    assert payload["business_id"] == SYKLI
    assert payload["accounts"] == "statutory Finnish GAAP accounts of the company itself"
    staff = next(i for i in payload["items"] if i["item"] == "employee_expenses")
    assert staff["values"]["2025"] == -3_347_551.13 and staff["label"] == "Personnel expenses"
    error, payload = call("get_statement", {"company": "FI:0681365-1", "statement": "cash_flow"})
    assert not error and "no cash flow" in payload["note"]
    error, payload = call("search_company", {"name": "sykli", "source": "fi"})
    assert not error and payload[0]["business_id"] == "FI:0681365-1"
    error, payload = call("list_line_items", {"source": "fi"})
    assert not error and any(i.get("sbr_codes") == ["fi_MC:x673"] for i in payload)


def test_listing_fixture_is_minimal() -> None:
    listing = json.loads((FIXTURES / f"financials-{SYKLI}.json").read_text(encoding="utf-8"))
    assert [f["financialDate"] for f in listing["financials"]] == ["2023-12-31", "2024-12-31", "2025-12-31"]
