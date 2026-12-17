"""Belgian companies, from the National Bank of Belgium (real responses of consult.cbso.nbb.be).

The fixtures keep only the numeric headings of each filing (no address, no names of people).
Electrabel's 2025 accounts (full model, filing 2026-00163354, a correction with the same figures
as 2026-00123219) were checked by hand against the PDF the NBB publishes: turnover 13,083,049,444,
operating charges 12,744,457,663, operating profit 1,241,821,336, profit before tax 5,023,357,980,
income taxes 23,328,155, profit for the period 5,000,029,826, total assets 20,524,145,594, equity
10,209,056,283 (rounded to the euro there, to the cent in the data). The small company 1009315385
files the abbreviated (2025) and micro (2024) models, which give a gross margin, not a turnover.
"""

from __future__ import annotations

import gzip
import json
import math
from pathlib import Path

import httpx
import pytest

import eurofin.sources.nbb as nbb
from eurofin import BelgianCompany
from eurofin.cache import DiskCache
from eurofin.danish import parse_national_id
from eurofin.exceptions import CompanyNotFound, NoFilingsFound
from eurofin.french import open_company
from eurofin.sources.nbb import NbbClient, normalise_enterprise_number, parse_csv

FIXTURES = Path(__file__).parent / "fixtures" / "nbb"
ELECTRABEL, SMALL = "0403170701", "1009315385"
_SEARCH = [
    {"cbe": ELECTRABEL, "name": "ELECTRABEL", "legalForm": "Public limited company",
     "legalFormCode": "014", "legalSituation": "Normal situation", "legalSituationCode": "000",
     "postalCode": "1000", "town": "Brussels"},
    {"cbe": "0999999999", "name": "ELECTRABEL TEST", "legalForm": None, "legalFormCode": None,
     "legalSituation": "Normal situation", "legalSituationCode": "000"},  # a natural person: never listed
]  # fmt: skip


def _handler(request: httpx.Request) -> httpx.Response:
    path = request.url.path
    if path == "/api/rs-consult/companies/search":
        return httpx.Response(200, json=_SEARCH)
    if path.startswith("/api/rs-consult/companies/"):
        file = FIXTURES / f"company-{path.split('/')[4]}.json"
    elif path == "/api/rs-consult/published-deposits":
        number = request.url.params["enterpriseNumber"]
        file = FIXTURES / f"deposits-{number}.json"
        if number == SMALL and file.exists():  # plus accounts of 2023 filed as PDF only
            body = json.loads(file.read_text(encoding="utf-8"))
            body["content"].append(
                {
                    **body["content"][-1],
                    "id": "pdf-2023",
                    "periodEndDate": "2023-12-31",
                    "importFileType": "PDF",
                }
            )
            return httpx.Response(200, json=body)
    elif path.startswith("/api/external/broker/public/deposits/consult/csv/"):
        file = FIXTURES / f"csv-{path.rsplit('/', 1)[1]}.csv"
    else:
        file = FIXTURES / "missing"
    if not file.exists():
        return httpx.Response(404, json={})
    return httpx.Response(200, content=file.read_bytes())


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> NbbClient:
    monkeypatch.setattr(nbb, "_MIN_INTERVAL", 0.0)
    return NbbClient(cache=DiskCache(tmp_path), http=httpx.Client(transport=httpx.MockTransport(_handler)))


def test_enterprise_numbers() -> None:
    assert (
        normalise_enterprise_number("BE 0403.170.701")
        == normalise_enterprise_number("403170701")
        == ELECTRABEL
    )
    with pytest.raises(ValueError, match="check digits"):
        normalise_enterprise_number("0403170702")
    with pytest.raises(ValueError, match="10 digits"):
        normalise_enterprise_number("2403170701")
    assert parse_national_id("BE:0403.170.701") == ("BE", ELECTRABEL)
    assert parse_national_id("0403170701") is None  # a bare number is never taken as Belgian


def test_full_model_hand_checked(client: NbbClient) -> None:
    company = BelgianCompany("BE0403170701", client=client)
    assert company.name == "ELECTRABEL"
    fin = company.financials(1)
    assert [f.id for f in fin.filings] == ["2026-00163354"]  # the correction, filed last
    income, balance = fin.income_statement().to_df()[2025], fin.balance_sheet().to_df()[2025]
    assert income["revenue"] == 13_083_049_444.33
    assert income["operating_expenses"] == -12_744_457_663.15
    assert income["operating_income"] == 1_241_821_336.29
    assert income["profit_before_tax"] == 5_023_357_980.32
    assert income["income_tax"] == -23_328_154.66
    assert income["net_income"] == 5_000_029_825.66
    assert balance["total_assets"] == balance["total_equity_and_liabilities"] == 20_524_145_593.63
    assert balance["total_equity"] == 10_209_056_283.35
    assert fin.check() == []
    details = fin.income_statement().details
    row = details[details["item"] == "net_income"].iloc[0]
    assert (row["concept"], row["unit"], row["decimals"]) == ("be:9904", "iso4217:EUR", 2)


def test_abbreviated_and_micro_models(client: NbbClient) -> None:
    fin = BelgianCompany(SMALL, client=client).financials()
    income = fin.income_statement().to_df()
    assert list(income.columns) == [2024, 2025]
    assert "revenue" not in income.index  # small companies may give their gross margin only
    assert income.loc["gross_margin", 2025] == 599_899.66
    assert income.loc["net_income", 2024] == 17_117.41
    assert math.isnan(income.loc["finance_income", 2024])  # the micro model has no such heading
    assert fin.balance_sheet().to_df().loc["total_assets", 2025] == 458_706.32
    assert fin.check() == []


def test_pdf_only_years_are_noted(client: NbbClient) -> None:
    fin = BelgianCompany(SMALL, client=client).financials(start=2023)
    notes = [(i.fiscal_year, i.check) for i in fin.check()]
    assert (2023, "PDF only") in notes


def test_inverted_sign_left_empty(client: NbbClient, monkeypatch: pytest.MonkeyPatch) -> None:
    real = nbb.parse_csv

    def negative_tax(content: bytes) -> dict[str, object]:
        parsed = real(content)
        values = parsed["values"]
        values["67/77"] = -values["67/77"]  # as if the tax had been filed negative
        return parsed

    monkeypatch.setattr(nbb, "parse_csv", negative_tax)
    fin = BelgianCompany(SMALL, client=client).financials(1)
    assert math.isnan(fin.income_statement(include_empty=True).to_df().loc["income_tax", 2025])
    assert [i.check for i in fin.check()] == ["sign"]


def test_errors(client: NbbClient) -> None:
    with pytest.raises(NoFilingsFound, match="PDF only"):
        BelgianCompany(ELECTRABEL, client=client).financials(consolidated=True)
    with pytest.raises(NoFilingsFound, match="structured"):
        BelgianCompany(ELECTRABEL, client=client).financials(start=2020, end=2022)
    with pytest.raises(CompanyNotFound):
        _ = BelgianCompany("0400378485", client=client).name


def test_search_and_dispatch(client: NbbClient) -> None:
    found = client.search("electrabel")
    assert [c["number"] for c in found] == [ELECTRABEL]
    assert isinstance(open_company("BE:0403.170.701"), BelgianCompany)
    assert isinstance(open_company("0403170701", source="be"), BelgianCompany)


def test_cache_keeps_figures_only(client: NbbClient, tmp_path: Path) -> None:
    BelgianCompany(ELECTRABEL, client=client).financials(1)
    cached = "".join(
        (gzip.decompress(p.read_bytes()) if p.suffix == ".gz" else p.read_bytes()).decode("utf-8", "replace")
        for p in tmp_path.rglob("*")
        if p.is_file()
    )
    assert "9904" in cached
    assert "Entity" not in cached and "Reference number" not in cached
    assert parse_csv(b'"Entity name","X"\n"70","1"\n')["values"] == {"70": 1.0}
