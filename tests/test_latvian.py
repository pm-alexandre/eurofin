"""Latvian companies (annual reports published as open data by the Register of Enterprises), offline.

Fixture: Latvenergo AS (registration number 40003032949), trimmed from the data.gov.lv DataStore
API by ``scripts/make_latvian_fixtures.py``: company (UGP) and group (UKGP) reports for 2023 to
2025, rounded to thousands of euros, and the 2011 company report, in lats. The 2023 group figures
were checked against Latvenergo's consolidated ESEF annual report (revenue 2,034,425 thousand
euros, profit before tax 388,529, net profit 350,917, total assets 4,127,922, equity 2,963,080,
cash 118,456, current liabilities 344,781, operating cash flow 575,682): every one matches.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from eurofin import CompanyNotFound, LatvianCompany, NoFilingsFound
from eurofin.cache import DiskCache
from eurofin.danish import parse_national_id
from eurofin.sources.ur import REGISTER, REPORTS, TABLES, UrClient, normalise_regcode, parse_report_header

FIXTURE = json.loads(
    (Path(__file__).parent / "fixtures" / "ur" / "40003032949.json").read_text(encoding="utf-8")
)
REGCODE = "40003032949"


def make_server(data: dict[str, Any]) -> Any:
    resources = {REGISTER: "register", REPORTS: "reports", **{v: k for k, v in TABLES.items()}}

    def serve(request: httpx.Request) -> httpx.Response:
        params = request.url.params
        name = resources[params["resource_id"]]
        rows = data[name]
        filters = json.loads(params.get("filters") or "{}")
        for key, wanted in filters.items():
            allowed = {str(w) for w in (wanted if isinstance(wanted, list) else [wanted])}
            rows = [r for r in rows if str(r[key]) in allowed]
        if "q" in params:
            rows = [r for r in rows if params["q"].casefold() in r["name"].casefold()]
        return httpx.Response(200, json={"success": True, "result": {"records": rows}})

    return serve


def client_for(tmp_path: Path, data: dict[str, Any] = FIXTURE) -> UrClient:
    http = httpx.Client(transport=httpx.MockTransport(make_server(data)))
    return UrClient(cache=DiskCache(tmp_path), http=http)


@pytest.fixture
def latvenergo(tmp_path: Path) -> LatvianCompany:
    return LatvianCompany(REGCODE, client=client_for(tmp_path))


def test_number_formats() -> None:
    assert normalise_regcode("4000 303 2949") == REGCODE == normalise_regcode("LV40003032949")
    with pytest.raises(ValueError, match="11 digits"):
        normalise_regcode("4000303294")
    assert parse_national_id("LV:40003032949") == ("LV", REGCODE)
    assert parse_national_id(REGCODE, "lv") == ("LV", REGCODE)
    assert parse_national_id(REGCODE) is None  # never guessed without a country


def test_group_accounts_match_the_esef_report(latvenergo: LatvianCompany) -> None:
    fin = latvenergo.financials(start=2023, end=2023, consolidated=True)
    assert fin.accounts == "consolidated" and fin.basis.startswith("consolidated")
    income = fin.income_statement().to_df()[2023]
    assert income["revenue"] == 2_034_425_000
    assert income["profit_before_tax"] == 388_529_000
    assert income["income_tax"] == -37_612_000  # a cost in the data, shown negative
    assert income["net_income"] == 350_917_000
    assert "operating_income" not in income.index  # not in the data: never computed
    balance = fin.balance_sheet().to_df()[2023]
    assert balance["total_assets"] == balance["total_equity_and_liabilities"] == 4_127_922_000
    assert balance["total_equity"] == 2_963_080_000 and balance["cash"] == 118_456_000
    assert balance["current_liabilities"] == 344_781_000
    # provisions are listed apart: liabilities and provisions = 344,781 + 801,821 + 18,240
    assert balance["total_liabilities"] == 1_164_842_000
    assert fin.cash_flow().to_df()[2023]["operating_cash_flow"] == 575_682_000
    assert fin.check() == []


def test_company_accounts_by_default(latvenergo: LatvianCompany) -> None:
    fin = latvenergo.financials()
    assert fin.accounts == "statutory" and list(fin.income_statement().to_df().columns) == [2023, 2024, 2025]
    assert fin.income_statement().to_df()[2025]["revenue"] == 949_824_000


def test_rounding_currency_and_provenance(latvenergo: LatvianCompany) -> None:
    details = (
        latvenergo.financials(start=2025, consolidated=True).income_statement().details.set_index("item")
    )
    revenue = details.loc["revenue"]
    assert revenue["concept"] == "lv:net_turnover" and revenue["xbrl_value"] == 1_566_107
    assert revenue["decimals"] == -3 and revenue["unit"] == "iso4217:EUR"
    old = latvenergo.financials(start=2011, end=2011)
    row = old.income_statement().details.set_index("item").loc["revenue"]
    assert row["unit"] == "iso4217:LVL" and row["decimals"] == 0 and row["value"] == 700_913_823
    assert any(i.check == "currency" for i in old.check())


def test_a_reconverted_report_replaces_the_earlier_one(tmp_path: Path) -> None:
    data = json.loads(json.dumps(FIXTURE))
    first = next(r for r in data["reports"] if r["id"] == 2341551)
    data["reports"].append({**first, "id": 9_999_999, "created_at": "2026-09-01T00:00:00"})
    income = next(r for r in data["income"] if r["statement_id"] == 2341551)
    data["income"].append({**income, "statement_id": 9_999_999, "net_turnover": 950_000})
    company = LatvianCompany(REGCODE, client=client_for(tmp_path, data))
    assert company.financials(years=1).income_statement().to_df()[2025]["revenue"] == 950_000_000


def test_headers_that_cannot_be_read_are_skipped() -> None:
    row = next(r for r in FIXTURE["reports"] if r["id"] == 168615)
    report = parse_report_header(row)
    assert report is not None and report.kind == "UGP" and report.fiscal_year == 2011  # legacy schema
    assert parse_report_header({**row, "rounded_to_nearest": "MILLIONS"}) is None  # never guess a scale
    assert parse_report_header({**row, "year_ended_on": None}) is None


def test_unknown_number_and_no_group_accounts(tmp_path: Path) -> None:
    with pytest.raises(CompanyNotFound, match="registration number"):
        LatvianCompany("40000000000", client=client_for(tmp_path)).financials()
    data = {**FIXTURE, "reports": [r for r in FIXTURE["reports"] if r["source_type"] != "UKGP"]}
    with pytest.raises(NoFilingsFound, match="no consolidated annual reports"):
        LatvianCompany(REGCODE, client=client_for(tmp_path, data)).financials(consolidated=True)


def test_search(tmp_path: Path) -> None:
    found = client_for(tmp_path).search("latvenergo")
    assert found[0] == {
        "regcode": REGCODE,
        "name": 'Akciju sabiedrība "Latvenergo"',
        "form": "Akciju sabiedrība",
        "registered": "1991-10-08",
        "status": "active",
    }


def test_cli_and_mcp(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from typer.testing import CliRunner

    import eurofin.cli
    import eurofin.latvian
    import eurofin.mcp_server
    from eurofin.cli import app

    from .test_mcp_server import call

    client = client_for(tmp_path)
    for module in (eurofin.latvian, eurofin.cli, eurofin.mcp_server):
        monkeypatch.setattr(module, "UrClient", lambda: client)
    result = CliRunner().invoke(
        app, ["show", "LV:40003032949", "-s", "all", "--from", "2025"], env={"COLUMNS": "200"}
    )
    assert result.exit_code == 0, result.output
    assert "statutory accounts of the company itself" in result.output and "950" in result.output
    found = CliRunner().invoke(app, ["search", "latvenergo", "--source", "lv"], env={"COLUMNS": "200"})
    assert "LV:40003032949" in found.output
    items = CliRunner().invoke(app, ["items", "--source", "lv", "-s", "balance"], env={"COLUMNS": "200"})
    assert "total_equities" in items.output
    error, payload = call("get_statement", {"company": "LV:40003032949", "statement": "income", "years": 1})
    assert not error, payload
    assert payload["registration_number"] == REGCODE
    rows = {r["item"]: r for r in payload["items"]}
    assert rows["revenue"]["values"]["2025"] == 949_824_000
    assert rows["revenue"]["label"] == "Net turnover (neto apgrozījums)"
    error, hits = call("search_company", {"name": "latvenergo", "source": "lv"})
    assert not error and hits[0]["regcode"] == "LV:40003032949"
    group = CliRunner().invoke(
        app,
        ["show", "LV:40003032949", "--from", "2023", "--to", "2023", "--consolidated"],
        env={"COLUMNS": "200"},
    )
    assert group.exit_code == 0, group.output
    assert "consolidated" in group.output and "2 034" in group.output.replace(",", " ")
    error, payload = call(
        "get_statement",
        {"company": "LV:40003032949", "statement": "income", "years": 3, "consolidated": True},
    )
    assert not error, payload
    rows = {r["item"]: r for r in payload["items"]}
    assert rows["revenue"]["values"]["2023"] == 2_034_425_000  # the group's ESEF report


def test_consolidated_option_reaches_latvian_accounts(latvenergo: LatvianCompany) -> None:
    from eurofin.company import load_facts, load_financials

    fin = load_financials(latvenergo, start=2023, end=2023, consolidated=True)
    assert fin.accounts == "consolidated"
    assert fin.income_statement().to_df().loc["revenue", 2023] == 2_034_425_000
    history = load_facts(latvenergo, "revenue", start=2023, end=2023, consolidated=True)
    assert history["value"].tolist() == [2_034_425_000]


def test_cash_flows_that_do_not_add_up_are_left_out() -> None:
    from eurofin.latvian import cash_flow_status

    flows = {
        "cfo_im_net_operating_cash_flow": 27_910_421,
        "cfi_net_investing_cash_flow": -45_490_043,
        "cff_net_financing_cash_flow": 28_474_676,
        "net_increase": -10_895_054,  # published with the wrong sign: cash rose
        "at_beginning_of_year": 12_725_465,
        "at_end_of_year": 23_620_519,
    }
    assert cash_flow_status({"cash_flow": flows}) == (True, False)
    missing = {**flows, "cfi_net_investing_cash_flow": None, "net_increase": 10_895_054}
    assert cash_flow_status({"cash_flow": missing}) == (False, True)
    slip = {**flows, "net_increase": 10_895_054, "cff_net_financing_cash_flow": 28_475_676}  # off by 1,000
    assert cash_flow_status({"cash_flow": slip}) == (True, True)
    assert cash_flow_status({}) == (False, False)


def test_exchange_rate_effect_published_with_the_opposite_sign() -> None:
    """Lidl Latvija, fiscal year 2024 (report 2089040): the three totals are right."""
    from eurofin.latvian import cash_flow_status

    flows = {
        "cfo_im_net_operating_cash_flow": 40_708_200,
        "cfi_net_investing_cash_flow": -36_469_296,
        "cff_net_financing_cash_flow": -2_400_000,
        "effect_of_exchange_rate_change": 357_104,  # cash fell by this amount
        "net_increase": 1_481_800,
        "at_beginning_of_year": 8_102_876,
        "at_end_of_year": 9_584_676,
    }
    assert cash_flow_status({"cash_flow": flows}) == (True, True)
    # A total that is wrong stays left out, whichever way the exchange effect is taken.
    wrong = {**flows, "cfi_net_investing_cash_flow": 36_469_296}
    assert cash_flow_status({"cash_flow": wrong}) == (False, True)


def test_net_income_gap_is_noted_not_corrected(latvenergo: LatvianCompany) -> None:
    # 2011: profit before tax 658,880,886 lats less taxes is 645,423,309, the net income 658,499,229.
    fin = latvenergo.financials(start=2011, end=2011)
    assert fin.income_statement().to_df()[2011]["net_income"] == 658_499_229
    assert any(i.check == "net income" and "645,423,309" in i.message for i in fin.check())
