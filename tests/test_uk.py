"""UK companies (Companies House): the API is mocked, documents are real accounts reduced to their figures.

Fixtures come from Companies House's free daily bulk file of 4 December 2026 (see
``scripts/make_uk_fixtures.py``); every value below was read on the published accounts:

- Blackbaud Global Limited (06995397), year to 31 December 2025, in USD thousands: turnover
  46,376; administrative expenses (20); operating profit 46,356; profit before tax and for the
  year 43,084; tax nil; creditors within one year (9,594); net current liabilities (9,445); total
  assets less current liabilities 135,448; net assets 116,639.
- Pendle Print Limited (02897158), year to 31 March 2026, in pounds, balance sheet only: current
  assets 176,377; creditors within one year (78,181); net current assets 98,196; net assets
  1,334,466. Its stocks (3,267) and provisions are shown but not tagged.
- Smith and Byford Limited (01074356), group accounts to 31 March 2026, in pounds. Group:
  turnover 63,948,200; cost of sales (35,985,917); gross profit 27,962,283; administrative
  expenses (19,060,421); operating profit 8,901,862; profit before tax 9,030,667; tax
  (2,167,614); profit 6,863,053; current assets 26,317,737; creditors within one year
  (9,474,391); net current assets 16,843,346; creditors after one year (2,584); net assets
  25,275,592. Company: current assets 29,134,838; creditors within one year (9,368,598); net
  current assets 19,766,240; net assets 22,263,952; profit for the year 6,709,967 (no profit and
  loss account of its own). Creditors are tagged without maturity: within one year with no
  dimension, after one year on the current / non-current axis.
"""

from __future__ import annotations

import base64
import math
from pathlib import Path
from typing import Any

import httpx
import pytest

from eurofin import UKCompany
from eurofin.cache import DiskCache
from eurofin.danish import parse_national_id
from eurofin.exceptions import CompanyNotFound, EurofinError
from eurofin.french import open_company
from eurofin.sources.companies_house import CompaniesHouseClient, normalise_company_number
from eurofin.sources.ixbrl import parse_ixbrl, parse_number

FIXTURES = Path(__file__).parent / "fixtures" / "companies_house"
DOCS = "https://document-api.company-information.service.gov.uk/document"
STORE = "https://s3.eu-west-2.amazonaws.com/document-api-images-live"
KEY = "test-key-not-a-secret"
COMPANIES = {
    "06995397": ("BLACKBAUD GLOBAL LIMITED", "2025-12-31", "full"),
    "02897158": ("PENDLE PRINT LIMITED", "2026-03-31", "total-exemption-full"),
    "01074356": ("SMITH AND BYFORD LIMITED", "2026-03-31", "group"),
}


def _history(number: str) -> dict[str, Any]:
    _, made_up, kind = COMPANIES[number]
    return {
        "total_count": 3,
        "items": [
            {
                "type": "AA",
                "date": "2026-11-28",
                "description": f"accounts-with-accounts-type-{kind}",
                "description_values": {"made_up_date": made_up},
                "transaction_id": f"T{number}",
                "links": {"document_metadata": f"{DOCS}/D{number}"},
            },
            {  # accounts filed on paper: PDF only
                "type": "AA",
                "date": "2009-10-01",
                "description": "accounts-with-accounts-type-small",
                "description_values": {"made_up_date": "2008-12-31"},
                "transaction_id": f"OLD{number}",
                "links": {"document_metadata": f"{DOCS}/OLD{number}"},
            },
            {  # not accounts: a change of accounting reference date
                "type": "AA01",
                "date": "2015-01-01",
                "description": "change-account-reference-date-company-current-extended",
                "description_values": {"made_up_date": "2014-12-31"},
                "transaction_id": "X",
                "links": {},
            },
        ],
    }


def companies_house(requests: list[httpx.Request]) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        url = str(request.url)
        if url.startswith(STORE):
            assert "authorization" not in request.headers  # the key never leaves Companies House
            number = request.url.path.rsplit("/", 1)[1].removeprefix("D").removesuffix(".html")
            return httpx.Response(200, content=(FIXTURES / f"{number}.html").read_bytes())
        expected = "Basic " + base64.b64encode(f"{KEY}:".encode()).decode()
        assert request.headers.get("authorization") == expected
        path = request.url.path
        if path.startswith("/company/") and path.endswith("/filing-history"):
            number = path.split("/")[2]
            assert request.url.params["category"] == "accounts"
            return httpx.Response(200, json=_history(number)) if number in COMPANIES else httpx.Response(404)
        if path.startswith("/company/"):
            number = path.split("/")[2]
            if number not in COMPANIES:
                return httpx.Response(404, json={"errors": [{"error": "company-profile-not-found"}]})
            return httpx.Response(200, json={"company_name": COMPANIES[number][0], "company_number": number})
        if path == "/search/companies":
            return httpx.Response(
                200,
                json={
                    "items": [
                        {
                            "title": "PENDLE PRINT LIMITED",
                            "company_number": "02897158",
                            "company_status": "active",
                        },
                        {
                            "title": "PENDLE PRINT OLD LTD",
                            "company_number": "01234567",
                            "company_status": "dissolved",
                        },
                    ]
                },
            )
        if path.startswith("/document/") and path.endswith("/content"):
            assert request.headers["accept"] == "application/xhtml+xml"
            document = path.split("/")[2]
            return httpx.Response(302, headers={"Location": f"{STORE}/{document}.html?X-Amz-Signature=abc"})
        if path.startswith("/document/OLD"):
            return httpx.Response(200, json={"resources": {"application/pdf": {}}, "links": {}})
        if path.startswith("/document/"):
            document = path.split("/")[2]
            return httpx.Response(
                200,
                json={
                    "resources": {"application/pdf": {}, "application/xhtml+xml": {}},
                    "links": {"document": f"{DOCS}/{document}/content"},
                },
            )
        return httpx.Response(404)

    return httpx.MockTransport(handler)


def client_for(
    tmp_path: Path, requests: list[httpx.Request] | None = None, key: str = KEY
) -> CompaniesHouseClient:
    http = httpx.Client(transport=companies_house(requests if requests is not None else []))
    client = CompaniesHouseClient(api_key=key, cache=DiskCache(tmp_path), http=http)
    client._last_call = -1e9
    return client


@pytest.fixture(autouse=True)
def no_wait(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("eurofin.sources.companies_house._MIN_INTERVAL", 0.0)


def test_company_numbers() -> None:
    assert normalise_company_number("GB 6995397") == "06995397"
    assert normalise_company_number("sc123456") == "SC123456"
    assert parse_national_id("GB:06995397") == ("GB", "06995397")
    assert parse_national_id("SC123456", "GB") == ("GB", "SC123456")
    with pytest.raises(ValueError, match="Companies House number"):
        normalise_company_number("GB123456789")  # a VAT number
    assert isinstance(open_company("GB:06995397"), UKCompany)


def test_full_accounts_in_their_own_currency(tmp_path: Path) -> None:
    company = UKCompany("06995397", client=client_for(tmp_path))
    assert company.name == "BLACKBAUD GLOBAL LIMITED"
    fin = company.financials(years=1)
    income = fin.income_statement().to_df()[2025]
    assert income["revenue"] == 46_376_000
    assert income["administrative_expenses"] == -20_000  # costs are shown negative
    assert income["operating_income"] == 46_356_000
    assert income["profit_before_tax"] == income["net_income"] == 43_084_000
    assert income["income_tax"] == 0
    balance = fin.balance_sheet().to_df()[2025]
    assert balance["current_liabilities"] == 9_594_000
    assert balance["net_current_assets"] == -9_445_000
    assert balance["total_assets_less_current_liabilities"] == 135_448_000
    assert balance["net_assets"] == balance["total_equity"] == 116_639_000
    assert "total_assets" not in balance.index  # the UK format has none: never computed
    details = fin.balance_sheet().details.set_index("item")
    assert details.loc["current_liabilities", "concept"] == "uk:Creditors[WithinOneYear]"
    assert details.loc["net_assets", "unit"] == "iso4217:USD" and details.loc["net_assets", "decimals"] == -3
    assert fin.check() == []


def test_balance_sheet_only_and_pdf_filings(tmp_path: Path) -> None:
    company = UKCompany("02897158", client=client_for(tmp_path))
    fin = company.financials(start=2008)
    balance = fin.balance_sheet().to_df()
    assert balance.loc["current_assets", 2026] == 176_377
    assert balance.loc["current_liabilities", 2026] == 78_181
    assert balance.loc["net_current_assets", 2026] == 98_196
    assert balance.loc["net_assets", 2026] == 1_334_466
    assert math.isnan(balance.loc["net_assets", 2008])  # filed as PDF: no figures
    assert "inventories" not in balance.index  # shown in the accounts but not tagged: not guessed
    assert fin.income_statement().to_df().empty
    issues = {(i.fiscal_year, i.check) for i in fin.check()}
    assert (2008, "PDF only") in issues and (2026, "no income statement") in issues


def test_documents_are_cached_and_the_key_stays_with_companies_house(tmp_path: Path) -> None:
    requests: list[httpx.Request] = []
    UKCompany("02897158", client=client_for(tmp_path, requests)).financials(years=1).balance_sheet()
    assert any(str(r.url).startswith(STORE) for r in requests)
    requests.clear()
    UKCompany("02897158", client=client_for(tmp_path, requests)).financials(years=1).balance_sheet()
    assert not any("/document/" in str(r.url) or str(r.url).startswith(STORE) for r in requests)


def test_errors(tmp_path: Path) -> None:
    with pytest.raises(EurofinError, match="CH_API_KEY"):
        UKCompany("02897158", client=client_for(tmp_path, key="")).financials()
    with pytest.raises(CompanyNotFound):
        _ = UKCompany("09999999", client=client_for(tmp_path)).name


def test_search(tmp_path: Path) -> None:
    found = client_for(tmp_path).search("pendle print")
    assert [r["number"] for r in found] == ["02897158", "01234567"]  # active first


def test_ixbrl_numbers() -> None:
    assert parse_number("1.234,5", "ixt:num-comma-decimal") == 1234.5
    assert parse_number("—", "ixt:fixed-zero") == 0.0
    assert parse_number("n/a") is None
    document = """<html xmlns:ns5="http://xbrl.frc.org.uk/fr/2025-01-01/core"
    xmlns:ix="http://www.xbrl.org/2013/inlineXBRL" xmlns:xbrli="http://www.xbrl.org/2003/instance"
    xmlns:xbrldi="http://xbrl.org/2006/xbrldi" xmlns:iso4217="http://www.xbrl.org/2003/iso4217">
    <ix:resources>
    <xbrli:context id="c"><xbrli:entity><xbrli:identifier scheme="x">1</xbrli:identifier></xbrli:entity>
      <xbrli:period><xbrli:instant>2026-03-31</xbrli:instant></xbrli:period></xbrli:context>
    <xbrli:context id="t"><xbrli:entity><xbrli:identifier scheme="x">1</xbrli:identifier>
      <xbrli:segment><xbrldi:typedMember dimension="ns5:AnalysisDimension"><ns5:d>7</ns5:d>
      </xbrldi:typedMember></xbrli:segment></xbrli:entity><xbrli:period><xbrli:instant>2026-03-31</xbrli:instant></xbrli:period>
    </xbrli:context>
    <xbrli:unit id="GBP"><xbrli:measure>iso4217:GBP</xbrli:measure></xbrli:unit>
    </ix:resources>
    <p>Net liabilities (<ix:nonFraction name="ns5:NetAssetsLiabilities" contextRef="c" unitRef="GBP"
      decimals="-3" scale="3" sign="-" format="ixt2:numdotdecimal">1,<b>234</b></ix:nonFraction>)</p>
    <ix:nonFraction name="ns5:Equity" contextRef="c" unitRef="GBP" decimals="0" xsi:nil="true"/>
    <ix:nonFraction name="ns5:Debtors" contextRef="t" unitRef="GBP" decimals="0">5</ix:nonFraction>
    <ix:nonFraction name="ns5:Creditors" contextRef="missing" unitRef="GBP" decimals="0">9</ix:nonFraction>
    </html>"""
    facts = {f.concept: f for f in parse_ixbrl(document)}
    net = facts["uk:NetAssetsLiabilities"]  # "ns5" is read as the FRS core taxonomy, whatever its year
    assert net.value == -1_234_000 and net.decimals == -3 and net.unit == "iso4217:GBP" and net.is_instant
    assert facts["uk:Equity"].value is None
    assert facts["uk:Debtors"].dimensions == {"uk:AnalysisDimension": "7"}  # typed dimension kept
    assert "uk:Creditors" not in facts  # unknown context: skipped, not guessed


def test_cli_and_mcp(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from typer.testing import CliRunner

    import eurofin.uk
    from eurofin.cli import app

    from .test_mcp_server import call

    client = client_for(tmp_path)
    monkeypatch.setattr(eurofin.uk, "CompaniesHouseClient", lambda: client)
    result = CliRunner().invoke(
        app, ["show", "GB:02897158", "-s", "balance", "--years", "1"], env={"COLUMNS": "200"}
    )
    assert result.exit_code == 0, result.output
    assert "1,334,466" in result.output or "1,334" in result.output
    error, payload = call("get_statement", {"company": "GB:06995397", "statement": "income", "years": 1})
    assert not error, payload
    assert payload["company_number"] == "06995397"
    rows = {r["item"]: r for r in payload["items"]}
    assert rows["revenue"]["values"]["2025"] == 46_376_000 and rows["revenue"]["label"] == "Turnover"


def test_group_accounts_and_creditors_without_maturity(tmp_path: Path) -> None:
    company = UKCompany("01074356", client=client_for(tmp_path))
    group = company.financials(years=1, consolidated=True)
    assert group.accounts == "consolidated"
    income = group.income_statement().to_df()[2026]
    assert income["revenue"] == 63_948_200 and income["cost_of_sales"] == -35_985_917
    assert income["gross_profit"] == 27_962_283 and income["administrative_expenses"] == -19_060_421
    assert income["operating_income"] == 8_901_862 and income["profit_before_tax"] == 9_030_667
    assert income["income_tax"] == -2_167_614 and income["net_income"] == 6_863_053
    balance = group.balance_sheet().to_df()[2026]
    assert balance["current_assets"] == 26_317_737
    assert balance["current_liabilities"] == 9_474_391  # untagged maturity, confirmed by the totals
    assert balance["net_current_assets"] == 16_843_346
    assert balance["non_current_liabilities"] == 2_584  # tagged as non-current instruments
    assert balance["net_assets"] == 25_275_592
    assert group.check() == []

    own = company.financials(years=1)
    assert own.accounts == "statutory"
    balance = own.balance_sheet().to_df()[2026]
    assert balance["current_assets"] == 29_134_838 and balance["current_liabilities"] == 9_368_598
    assert balance["net_current_assets"] == 19_766_240 and balance["net_assets"] == 22_263_952
    assert own.income_statement().to_df()[2026]["net_income"] == 6_709_967
    assert math.isnan(
        own.income_statement().to_df()[2026].get("revenue", math.nan)
    )  # group figure, not the company's

    pendle = UKCompany("02897158", client=client_for(tmp_path)).financials(years=1, consolidated=True)
    assert ("no group accounts" in {i.check for i in pendle.check()}) and pendle.balance_sheet().to_df().empty


def test_bare_creditors_need_the_totals_to_agree() -> None:
    from datetime import date

    from eurofin.filing import Fact
    from eurofin.uk import main_facts

    def fact(concept: str, value: float) -> Fact:
        return Fact(concept, float(value), "iso4217:GBP", 0, None, date(2026, 3, 31))

    agreeing = main_facts(
        [fact("uk:CurrentAssets", 100), fact("uk:Creditors", 30), fact("uk:NetCurrentAssetsLiabilities", 70)]
    )
    assert "uk:Creditors[WithinOneYear]" in {f.concept for f in agreeing}
    total = main_facts(
        [fact("uk:CurrentAssets", 100), fact("uk:Creditors", 50), fact("uk:NetCurrentAssetsLiabilities", 70)]
    )
    assert "uk:Creditors[WithinOneYear]" not in {f.concept for f in total}  # maybe all creditors: not read


def test_raw_facts_of_uk_accounts(tmp_path: Path) -> None:
    from eurofin.company import load_report

    company = UKCompany("01074356", client=client_for(tmp_path))
    report = load_report(company, 2026)
    parts = report.query("equity", dimensional=True, own_year=True)
    capital = parts[parts["dimensions"] == "uk:EquityClassesDimension=uk:ShareCapital"]
    assert capital["value"].tolist() == [50_014.0]  # tagged twice in the document, one row
    group = load_report(company, consolidated=True).query("turnover", own_year=True)
    assert group[group["dimensions"] == ""]["value"].tolist() == [63_948_200.0]
    by_country = group[group["dimensions"] == "uk:GeographicSegmentsDimension=frs-countries:UnitedKingdom"]
    assert by_country["value"].tolist() == [63_948_200.0]  # all of it in the UK
