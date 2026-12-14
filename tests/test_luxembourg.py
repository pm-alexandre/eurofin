"""Luxembourg companies, from STATEC's open data (real entries of data.public.lu files).

The fixtures are entries copied unchanged from the high-value dataset files of 2024 and 2025
(accounts of fiscal 2023 and 2024). RTL Group S.A.'s figures were checked by hand against its
published 2024 annual report (profit appropriation of RTL Group SA): profit for the financial year
12,704,078 euros (2023: 69,677,341), share premium 3,296,898,772 (2023: 3,652,764,148), profit
brought forward 70,963,534. Redevco Properties Luxembourg filed its 2024 balance sheet three times;
STATEC lists 3923391 as cancelled by a correction.
"""

from __future__ import annotations

import math
from pathlib import Path

import httpx
import pytest

from eurofin import LuxembourgCompany
from eurofin.cache import DiskCache
from eurofin.danish import parse_national_id
from eurofin.exceptions import NoFilingsFound
from eurofin.french import open_company
from eurofin.sources.statec import StatecClient, normalise_rcs

FIXTURES = Path(__file__).parent / "fixtures" / "statec"
DOWNLOAD = "https://download.data.public.lu/resources/test/"
RTL, BARINGS, OSVETA, REDEVCO = "B10807", "B199270", "B232626", "B257853"


class _Portal:
    """data.public.lu, as a MockTransport handler counting the large downloads."""

    def __init__(self) -> None:
        self.downloads: list[str] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url.startswith(DOWNLOAD):
            name = url.rsplit("/", 1)[1]
            self.downloads.append(name)
            return httpx.Response(200, content=(FIXTURES / name).read_bytes())
        if "depots-annules" in url:
            return httpx.Response(
                200,
                json={
                    "resources": [
                        {"title": "cancellation-2012-2026q3.xml", "url": DOWNLOAD + "cancellation.xml"}
                    ]
                },
            )
        for year in (2024, 2025):
            if url.endswith(f"annual-deposits-{year}/"):
                name = f"hvd.annualdeposits{year}.json"
                return httpx.Response(200, json={"resources": [{"title": name, "url": DOWNLOAD + name}]})
        return httpx.Response(404, json={"message": "Not found"})


@pytest.fixture
def portal() -> _Portal:
    return _Portal()


@pytest.fixture
def client(tmp_path: Path, portal: _Portal) -> StatecClient:
    return StatecClient(cache=DiskCache(tmp_path), http=httpx.Client(transport=httpx.MockTransport(portal)))


def test_rcs_numbers() -> None:
    assert normalise_rcs("b 10.807") == normalise_rcs("LUB10807") == RTL
    assert parse_national_id("LU:B10807") == parse_national_id("B 10807", "LU") == ("LU", RTL)
    with pytest.raises(ValueError, match="sole trader"):
        normalise_rcs("A12345")
    with pytest.raises(ValueError, match="RCS number"):
        normalise_rcs("10807")
    assert parse_national_id("B10807") is None  # without a country it may be a name


def test_full_accounts_hand_checked(client: StatecClient) -> None:
    rtl = LuxembourgCompany(RTL, client=client)
    assert rtl.name == "RTL Group S.A."
    fin = rtl.financials()
    assert [f.fiscal_year for f in fin.filings] == [2024, 2023, 2022]
    income, balance = fin.income_statement().to_df(), fin.balance_sheet().to_df()
    assert income.loc["net_income", 2024] == 12_704_078.0
    assert income.loc["net_income", 2023] == 69_677_341.0  # its own 2023 accounts
    assert income.loc["finance_costs", 2024] == -238_244_146.0  # charges negative, as filed
    assert income.loc["income_from_participations", 2024] == 54_161_888.0
    assert balance.loc["total_assets", 2024] == balance.loc["total_equity_and_liabilities", 2024]
    assert balance.loc["total_assets", 2024] == 7_399_636_596.0
    assert balance.loc["total_equity", 2024] == 3_598_667_765.0
    assert balance.loc["share_premium", 2024] == 3_296_898_772.0
    assert balance.loc["share_premium", 2023] == 3_652_764_148.0
    assert balance.loc["retained_earnings", 2024] == 70_963_534.0
    assert "revenue" not in income.index  # a holding company: no turnover
    notes = [(i.fiscal_year, i.check) for i in fin.check()]
    assert notes == [(2022, "comparatives")]  # 2022 from the 2023 accounts' previous-year column
    details = fin.income_statement().details
    row = details[(details["item"] == "net_income") & (details["fiscal_year"] == 2024)].iloc[0]
    assert (row["concept"], row["unit"], row["filing_id"]) == (
        "lu:8_ResultEx_2020",
        "iso4217:EUR",
        "3896965+3896967",
    )


def test_abbreviated_accounts(client: StatecClient) -> None:
    fin = LuxembourgCompany(BARINGS, client=client).financials(start=2024)
    income = fin.income_statement().to_df()
    assert income.loc["gross_margin", 2024] == 85_376.0
    assert income.loc["net_income", 2024] == 10_037.0
    assert fin.balance_sheet().to_df().loc["current_liabilities", 2024] == 184_962.0
    assert fin.check() == []


def test_confidential_income_statement(client: StatecClient) -> None:
    fin = LuxembourgCompany(OSVETA, client=client).financials(start=2024)
    assert fin.balance_sheet().to_df().loc["total_equity", 2024] == -30_062.65
    income = fin.income_statement(include_empty=True).to_df()
    assert income.loc["net_income", 2024] == -2_706.2  # as shown in the balance sheet's equity
    assert math.isnan(income.loc["gross_margin", 2024])
    assert [i.check for i in fin.check()] == ["income statement"]


def test_cancelled_filings_are_dropped(client: StatecClient) -> None:
    docs = [d.doc for d in client.declarations(REDEVCO, [2025])]
    assert 3923391 not in docs and 3923424 in docs
    filings = LuxembourgCompany(REDEVCO, client=client).annual_accounts()
    assert filings[0].id == "3923424"  # the correction, filed last


def test_errors_search_and_dispatch(client: StatecClient) -> None:
    with pytest.raises(NoFilingsFound, match="not group accounts"):
        LuxembourgCompany(RTL, client=client).financials(consolidated=True)
    with pytest.raises(NoFilingsFound, match="no annual accounts"):
        LuxembourgCompany("B999999", client=client).financials()
    assert client.search("rtl group") == [{"number": RTL, "name": "RTL Group S.A."}]
    assert isinstance(open_company("LU:B10807"), LuxembourgCompany)


def test_files_are_downloaded_once_and_not_kept(
    client: StatecClient, portal: _Portal, tmp_path: Path
) -> None:
    assert not client.has_data()
    LuxembourgCompany(RTL, client=client).financials()
    LuxembourgCompany(BARINGS, client=client).financials()
    assert sorted(portal.downloads) == [
        "cancellation.xml",
        "hvd.annualdeposits2024.json",
        "hvd.annualdeposits2025.json",
    ]
    assert client.has_data()
    kept = sorted(p.name for p in (tmp_path / "lu").iterdir())
    assert not [name for name in kept if name.endswith(".xml") or "annualdeposits" in name]
    fresh = StatecClient(cache=DiskCache(tmp_path), http=httpx.Client(transport=httpx.MockTransport(portal)))
    assert LuxembourgCompany(RTL, client=fresh).financials().filings[0].fiscal_year == 2024
    assert len(portal.downloads) == 3  # read back from the cache
