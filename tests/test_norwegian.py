"""Norwegian companies, from the Register of Company Accounts (real responses of data.brreg.no).

Equinor's group figures were checked against its ESEF annual reports (net income 11,904 /
8,829 / 5,058 million dollars for 2023-2025, total assets 143,580 / 131,141 / 131,727). 40 GRADER
AS filed its 2023 financial expenses negative (-101,122 while their only component, interest,
is +101,122); B2 Impact filed its 2025 group tax charge negative (profit 802 - 180 = 621 million).
"""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from eurofin import NorwegianCompany, compare
from eurofin.cache import DiskCache
from eurofin.exceptions import EurofinError, NoFilingsFound
from eurofin.find import find_company
from eurofin.french import open_company
from eurofin.sources.brreg import BrregClient, normalise_orgnr

FIXTURES = Path(__file__).parent / "fixtures" / "brreg"
EQUINOR, FORTY_DEGREES, B2 = "923609016", "925984760", "992249986"


def _handler(request: httpx.Request) -> httpx.Response:
    path = request.url.path
    if path.endswith("/984851006"):  # DNB Bank: the register answers 500 for banks and insurers
        return httpx.Response(500, text="Internal Server Error")
    if path.startswith("/regnskapsregisteret/regnskap/"):
        file = FIXTURES / f"accounts-{path.rsplit('/', 1)[1]}.json"
    elif path == "/enhetsregisteret/api/enheter":
        units = json.loads((FIXTURES / "search-equinor.json").read_text(encoding="utf-8"))
        # A sole proprietorship is named after its owner: never listed.
        units["_embedded"]["enheter"].append(
            {
                "organisasjonsnummer": "999999999",
                "navn": "OLA NORDMANN EQUINOR",
                "organisasjonsform": {"kode": "ENK"},
            }
        )
        return httpx.Response(200, json=units)
    else:
        file = FIXTURES / f"entity-{path.rsplit('/', 1)[1]}.json"
    if not file.exists():
        return httpx.Response(404, json={})
    return httpx.Response(200, content=file.read_bytes())


@pytest.fixture
def client(tmp_path: Path) -> BrregClient:
    return BrregClient(cache=DiskCache(tmp_path), http=httpx.Client(transport=httpx.MockTransport(_handler)))


def test_organisation_numbers() -> None:
    assert normalise_orgnr("923 609 016") == normalise_orgnr("NO 923609016 MVA") == EQUINOR
    with pytest.raises(ValueError, match="check digit"):
        normalise_orgnr("923609017")
    with pytest.raises(ValueError, match="9 digits"):
        normalise_orgnr("92360901")


def test_group_accounts_match_the_esef_reports(client: BrregClient) -> None:
    equinor = NorwegianCompany(EQUINOR, client=client)
    assert equinor.name == "EQUINOR ASA"
    fin = equinor.financials(consolidated=True)
    income, balance = fin.income_statement(), fin.balance_sheet()
    assert income.to_df().loc["net_income"].tolist() == [11_904e6, 8_829e6, 5_058e6]
    assert income.to_df().loc["income_tax"].tolist() == [-25_980e6, -22_157e6, -20_030e6]
    assert balance.to_df().loc["total_assets"].tolist() == [143_580e6, 131_141e6, 131_727e6]
    assert income.currencies == ["USD"]
    row = income.details.query("item == 'net_income' and fiscal_year == 2024").iloc[0]
    assert row["concept"] == "no:resultatregnskapResultat.aarsresultat"
    assert row["unit"] == "iso4217:USD" and row["decimals"] == -6  # drawn up in millions
    assert fin.check() == []
    assert fin.accounts == "consolidated"


def test_company_accounts_are_the_default(client: BrregClient) -> None:
    fin = NorwegianCompany(EQUINOR, client=client).financials()
    assert fin.accounts == "statutory"
    assert [f.accounts.consolidated for f in fin.filings] == [False, False, False]


def test_expenses_filed_negative_are_left_empty(client: BrregClient) -> None:
    fin = NorwegianCompany(FORTY_DEGREES, client=client).financials(start=2023, end=2023)
    income = fin.income_statement(include_empty=True).to_df()
    assert pd_isna(income.loc["finance_costs", 2023])  # filed -101,122: not guessed
    assert income.loc["financial_result", 2023] == -101_122
    assert income.loc["income_tax", 2023] == 87_985  # a tax income, filed negative on purpose
    issues = [i for i in fin.check() if i.check == "sign"]
    assert len(issues) == 1 and "finance_costs filed negative (-101,122)" in issues[0].message

    group = NorwegianCompany(B2, client=client).financials(start=2025, end=2025, consolidated=True)
    assert pd_isna(group.income_statement(include_empty=True).to_df().loc["income_tax", 2025])
    assert any("income_tax filed negative" in i.message for i in group.check())


def test_no_group_accounts(client: BrregClient) -> None:
    with pytest.raises(NoFilingsFound, match="files no group accounts"):
        NorwegianCompany(FORTY_DEGREES, client=client).financials(consolidated=True)
    with pytest.raises(NoFilingsFound, match="publishes no annual accounts"):
        NorwegianCompany("974760673", client=client).financials()
    with pytest.raises(EurofinError, match="banks, insurers"):
        NorwegianCompany("984851006", client=client).financials()


def test_search_leaves_out_sole_proprietorships(client: BrregClient) -> None:
    found = client.search("equinor", limit=20)
    assert found[0] == {
        "number": EQUINOR,
        "name": "EQUINOR ASA",
        "form": "ASA",
        "status": "active",
        "registered": "1995-03-12",
        "activity": "",
        "employees": "",
    }
    assert all(r["form"] != "ENK" for r in found) and "999999999" not in {r["number"] for r in found}


def test_lookup_and_compare(client: BrregClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("eurofin.norwegian.BrregClient", lambda: client)
    monkeypatch.setattr("eurofin.find.BrregClient", lambda: client)
    company = open_company("NO:923 609 016")
    assert isinstance(company, NorwegianCompany) and company.orgnr == EQUINOR
    assert isinstance(open_company("923609016", country="NO"), NorwegianCompany)
    table = compare(["NO:923609016"], "net_income", consolidated=True)
    assert table.loc["EQUINOR ASA"].tolist() == [11_904e6, 8_829e6, 5_058e6]
    found = find_company("equinor", sources=["NO"])
    assert found["id"].tolist()[0] == "NO:923609016"


def pd_isna(value: object) -> bool:
    return value != value  # NaN is the only value not equal to itself
