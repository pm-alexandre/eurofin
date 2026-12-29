"""Estonian companies from the e-Business Register open data (fixtures: real rows, trimmed)."""

from __future__ import annotations

import io
import json
import zipfile
from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest

from eurofin import EstonianCompany
from eurofin.cache import DiskCache
from eurofin.danish import parse_national_id
from eurofin.exceptions import CompanyNotFound, EurofinError, NoFilingsFound
from eurofin.sources.ariregister import BASE_URL, LISTING, AriregisterClient, normalise_code

FIXTURES = Path(__file__).parent / "fixtures" / "ariregister"
HORTICOM = "10003666"
TALLINK = "10238429"
YEARS = (2022, 2023, 2024, 2025)


def _zipped(name: str, encoding: str = "utf-8") -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr(
            f"{name}.csv", (FIXTURES / f"{name}.csv").read_text(encoding="utf-8").encode(encoding)
        )
    return buffer.getvalue()


def _site(requests: list[str]) -> httpx.MockTransport:
    files = {
        "/sites/default/files/1.aruannete_yldandmed_kuni_30112026_0.zip": _zipped("general"),
        "/sites/default/files/avaandmed/ettevotja_rekvisiidid__lihtandmed.csv.zip": _zipped(
            "register", "utf-8-sig"
        ),
    }
    files["/sites/default/files/2.EMTAK_myygitulu_kuni_30112026_0.zip"] = _zipped("activities", "utf-8-sig")
    files["/sites/default/files/3.myygitulu_geograafiline_kuni_30112026_0.zip"] = _zipped(
        "countries", "utf-8-sig"
    )
    for year in YEARS:
        files[f"/sites/default/files/4.{year}_aruannete_elemendid_kuni_30112026_0.zip"] = _zipped(
            f"elements-{year}"
        )
    page = "".join(f'<a href="{path}">file</a>' for path in files)

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request.url.path)
        if str(request.url) == LISTING:
            return httpx.Response(200, text=page)
        if request.url.path in files:
            return httpx.Response(200, content=files[request.url.path])
        return httpx.Response(404)

    return httpx.MockTransport(handler)


def client_for(tmp_path: Path, requests: list[str] | None = None) -> AriregisterClient:
    http = httpx.Client(base_url=BASE_URL, transport=_site(requests if requests is not None else []))
    return AriregisterClient(cache=DiskCache(tmp_path), http=http)


@pytest.fixture
def horticom(tmp_path: Path) -> EstonianCompany:
    return EstonianCompany(HORTICOM, client=client_for(tmp_path))


def test_registry_codes() -> None:
    assert normalise_code("EE 1023 8429") == normalise_code("ee10238429") == TALLINK
    assert parse_national_id("EE:10238429") == ("EE", TALLINK)
    assert parse_national_id("10238429", "ee") == ("EE", TALLINK)
    with pytest.raises(ValueError, match="8 digits"):
        normalise_code("EE101335276")  # a VAT number, not a registry code


def test_group_and_company_figures(horticom: EstonianCompany) -> None:
    assert horticom.name == "Horticom OÜ"
    group = horticom.financials(start=2024, end=2025, consolidated=True)
    assert group.accounts == "consolidated" and "group" in (group.basis or "")
    income = group.income_statement().to_df()
    # As filed (euros): expenses are negative in the report itself, no sign is flipped.
    assert income.loc["revenue", 2024] == 13_410_453
    assert income.loc["employee_expenses", 2024] == -1_949_549
    assert income.loc["operating_income", 2024] == 489_432
    assert income.loc["net_income", 2024] == 384_708
    balance = group.balance_sheet().to_df()
    assert balance.loc["total_assets", 2024] == 5_846_419
    # The balance sheet adds up: equity plus liabilities equals total assets.
    for year in (2024, 2025):
        assert balance.loc["total_equity", year] + balance.loc["total_liabilities", year] == pytest.approx(
            balance.loc["total_assets", year], abs=1
        )
    company = horticom.financials(start=2024, end=2024).income_statement().to_df()
    assert company.loc["revenue", 2024] == 10_489_884
    details = group.income_statement().details.set_index(["item", "fiscal_year"])
    row = details.loc[("revenue", 2024)]
    assert row["concept"] == "ee:RevenueConsolidated" and row["unit"] == "iso4217:EUR"
    assert row["decimals"] == 0 and str(row["period_end"]) == "2024-07-31"
    assert group.cash_flow().to_df().empty
    assert group.check() == []


def test_fiscal_years_that_are_not_twelve_months_are_noted(horticom: EstonianCompany) -> None:
    issues = {i.check: i.message for i in horticom.financials(start=2020, end=2020).check()}
    assert "11 months" in issues["duration"]  # 1 September 2019 to 31 July 2020
    assert "no figures" in issues["figures"]  # the 2020 elements are not in the fixtures


def test_ifrs_filers_give_only_revenue_and_assets(tmp_path: Path) -> None:
    tallink = EstonianCompany(TALLINK, client=client_for(tmp_path))
    group = tallink.financials(start=2022, end=2025, consolidated=True)
    revenue = group.income_statement().to_df().loc["revenue"]
    # 2022 equals Tallink Grupp's ESEF report (revenue 771,387 and total assets 1,691,642 EUR thousands).
    assert revenue[2022] == 771_387_000
    assert group.balance_sheet().to_df().loc["total_assets", 2022] == 1_691_642_000
    assert revenue.tolist() == [771_387_000, 835_325_000, 785_822_000, 765_288_000]
    assert group.income_statement().details["concept"].iloc[0] == "ee:pdf:Müügitulu"
    assert {i.check for i in group.check()} == {"PDF report"}


def test_a_completed_report_replaces_the_first_filing(tmp_path: Path) -> None:
    tallink = EstonianCompany(TALLINK, client=client_for(tmp_path))
    report_2023 = next(r for r in tallink._all_reports() if r.fiscal_year == 2023)
    assert report_2023.filed_id is not None and report_2023.id != report_2023.filed_id
    income = tallink.financials(start=2023, end=2023).income_statement().to_df()
    assert income.loc["revenue", 2023] == 429_692_000 and income.loc["net_income", 2023] == 49_118_000


def test_files_are_cached_and_reused(tmp_path: Path) -> None:
    requests: list[str] = []
    EstonianCompany(HORTICOM, client=client_for(tmp_path, requests)).financials(start=2025)
    first = list(requests)
    assert any("4.2025" in r for r in first) and not any("4.2022" in r for r in first)  # only years needed
    requests.clear()
    EstonianCompany(HORTICOM, client=client_for(tmp_path, requests)).financials(start=2025)
    assert requests == []  # everything from the cache
    meta = json.loads((tmp_path / "ee" / "general.json").read_text(encoding="utf-8"))
    meta["fetched"] = 0  # a month old: downloaded again
    (tmp_path / "ee" / "general.json").write_text(json.dumps(meta), encoding="utf-8")
    EstonianCompany(HORTICOM, client=client_for(tmp_path, requests)).financials(start=2025)
    assert any("yldandmed" in r for r in requests)


def test_unknown_company_and_no_group_accounts(tmp_path: Path) -> None:
    with pytest.raises(CompanyNotFound, match="registry code"):
        EstonianCompany("12345678", client=client_for(tmp_path)).financials()
    with pytest.raises(NoFilingsFound, match="2019"):
        EstonianCompany(HORTICOM, client=client_for(tmp_path)).financials(start=2010, end=2015)


def test_search(tmp_path: Path) -> None:
    found = client_for(tmp_path).search("tallink")
    assert [r["code"] for r in found] == ["10710010", "10238429", "14414082"]  # whole words first
    assert client_for(tmp_path).search("tallink grupp")[0]["name"] == "Aktsiaselts Tallink Grupp"
    assert client_for(tmp_path).search("   ") == []


def test_cli_and_mcp(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from typer.testing import CliRunner

    import eurofin.cli
    import eurofin.estonian
    import eurofin.mcp_server
    from eurofin.cli import app

    from .test_mcp_server import call

    client = client_for(tmp_path)
    for module in (eurofin.estonian, eurofin.cli, eurofin.mcp_server):
        monkeypatch.setattr(module, "AriregisterClient", lambda: client)
    env = {"COLUMNS": "200"}
    result = CliRunner().invoke(
        app, ["show", "EE:10003666", "-s", "all", "--consolidated", "--from", "2024"], env=env
    )
    assert result.exit_code == 0, result.output
    assert "13,410" in result.output and "holds no cash flow statement" in result.output
    found = CliRunner().invoke(app, ["search", "tallink grupp", "--source", "ee"], env=env)
    assert "EE:10238429" in found.output
    items = CliRunner().invoke(app, ["items", "--source", "ee", "-s", "income"], env=env)
    assert "TotalAnnualPeriodProfitLoss" in items.output
    error, payload = call(
        "get_statement", {"company": "EE:10003666", "statement": "income", "years": 2, "consolidated": True}
    )
    assert not error, payload
    assert payload["registry_code"] == HORTICOM
    rows = {r["item"]: r for r in payload["items"]}
    assert rows["revenue"]["values"]["2024"] == 13_410_453
    assert rows["revenue"]["label"] == "Revenue (müügitulu)"
    error, hits = call("search_company", {"name": "tallink grupp", "source": "ee"})
    assert not error and hits[0]["code"] == "EE:10238429"
    error, listed = call("list_line_items", {"source": "ee"})
    assert not error and any(i.get("elements") == ["Revenue"] for i in listed)


def test_sales_by_activity_and_country_say_whose_they_are(horticom: EstonianCompany) -> None:
    activities = horticom.sales("activity", start=2024, end=2024)
    assert dict(zip(activities["code"], activities["value"], strict=True)) == {
        "4675": 4_158_523,
        "4649": 3_042_328,
        "46221": 1_963_137,
        "46211": 1_325_896,
    }
    assert activities["value"].sum() == 10_489_884  # the company's own revenue
    assert set(activities["scope"]) == {"company"} and set(activities["name"]) == {"Wholesale trade"}
    assert activities.loc[activities["main"], "code"].tolist() == ["4675"]
    countries = horticom.sales("country", start=2024, end=2024)
    # Same report, but this split covers the group: 13,410,453 of consolidated revenue.
    assert countries["value"].sum() == pytest.approx(13_410_453, abs=2)
    assert set(countries["scope"]) == {"group"}
    assert countries["name"].tolist() == ["Estonia", "Lithuania", "Other EU countries", "Latvia"]
    assert countries["share"].sum() == pytest.approx(1)
    assert "main" not in countries


def test_sales_that_match_no_revenue_are_flagged(tmp_path: Path) -> None:
    tallink = EstonianCompany(TALLINK, client=client_for(tmp_path))
    frame = tallink.sales(start=2024, end=2024)
    assert frame.iloc[0]["code"] == "50101" and frame.iloc[0]["value"] == 145_866_000
    assert set(frame["scope"]) == {"unclear"}
    assert tallink.sales("country", start=2024, end=2024).empty
    with pytest.raises(ValueError, match="activity"):
        tallink.sales("product")  # type: ignore[arg-type]


class _Cut(httpx.SyncByteStream):
    """A response body whose connection drops halfway."""

    def __iter__(self) -> Iterator[bytes]:
        yield b"half"
        raise httpx.RemoteProtocolError("peer closed connection")


def test_a_cut_download_resumes_where_it_stopped(tmp_path: Path) -> None:
    ranges: list[str | None] = []

    def handler(request: httpx.Request) -> httpx.Response:
        ranges.append(request.headers.get("Range"))
        if len(ranges) == 1:
            return httpx.Response(200, stream=_Cut())
        return httpx.Response(206, content=b" and half")

    http = httpx.Client(base_url=BASE_URL, transport=httpx.MockTransport(handler))
    client = AriregisterClient(cache=DiskCache(tmp_path), http=http)
    assert client._get("/file.zip") == b"half and half"
    assert ranges == [None, "bytes=4-"]


def test_a_dead_server_is_a_clear_error(tmp_path: Path) -> None:
    http = httpx.Client(base_url=BASE_URL, transport=httpx.MockTransport(lambda _: httpx.Response(503)))
    with pytest.raises(EurofinError, match="unreachable"):
        AriregisterClient(cache=DiskCache(tmp_path), http=http)._get("/file.zip")
