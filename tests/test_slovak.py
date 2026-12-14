"""Slovak companies (Register of Financial Statements, RÚZ), offline.

Fixtures: OLO a.s. (IČO 00681300), standard form "Úč POD", fiscal years 2023 to 2025, trimmed
from the register's API by ``scripts/make_slovak_fixtures.py``. The 2025 values were checked by
hand against the notes to the financial statements filed by the company (revenue, profit before
tax, net profit, equity), and the 2024 revenue against the prior-year column of those notes.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from eurofin import SlovakCompany
from eurofin.cache import DiskCache
from eurofin.danish import parse_national_id
from eurofin.sources.ruz import RuzClient, normalise_ico, parse_report

FIXTURES = Path(__file__).parent / "fixtures" / "ruz"
ICO = "00681300"


def serve(request: httpx.Request) -> httpx.Response:
    path = request.url.path.rsplit("/", 1)[-1]
    params = dict(request.url.params)
    if path == "uctovne-jednotky":
        return httpx.Response(
            200, json={"id": [18588] if params.get("ico") == ICO else [], "existujeDalsieId": False}
        )
    name = "uctovna-jednotka.json" if path == "uctovna-jednotka" else f"{path}-{params.get('id')}.json"
    file = FIXTURES / name
    if not file.exists():
        return httpx.Response(404)
    return httpx.Response(200, json=json.loads(file.read_text(encoding="utf-8")))


@pytest.fixture
def client(tmp_path: Path) -> RuzClient:
    http = httpx.Client(transport=httpx.MockTransport(serve))
    return RuzClient(cache=DiskCache(tmp_path), http=http)


@pytest.fixture
def olo(client: RuzClient) -> SlovakCompany:
    return SlovakCompany(ICO, client=client)


def test_number_formats() -> None:
    assert normalise_ico("681 300") == ICO and normalise_ico("SK00681300") == ICO
    with pytest.raises(ValueError, match="IČO"):
        normalise_ico("12-34")
    assert parse_national_id("SK:00681300") == ("SK", ICO)
    assert parse_national_id("00681300", "sk") == ("SK", ICO)
    assert parse_national_id("00681300") is None  # 8 digits alone: never guessed


def test_values_match_the_filed_accounts(olo: SlovakCompany) -> None:
    fin = olo.financials(start=2023)
    assert olo.name.endswith("OLO a.s.") and fin.accounts == "statutory"
    income = fin.income_statement().to_df()[2025]
    assert income["revenue"] == 44_497_217
    assert income["profit_before_tax"] == 4_279_538
    assert income["income_tax"] == -978_047  # a cost on the form, shown negative
    assert income["net_income"] == 3_301_491
    assert income["employee_expenses"] == -23_805_400
    balance = fin.balance_sheet().to_df()[2025]
    assert balance["total_equity"] == 53_063_119
    assert balance["total_assets"] == balance["total_equity_and_liabilities"] == 64_272_783
    assert fin.check() == []  # the forms add up


def test_a_refiled_year_uses_the_latest_filing(olo: SlovakCompany) -> None:
    # 2024 was filed twice (March and September 2025); the second filing corrected revenue.
    income = olo.financials(start=2024, end=2024).income_statement().to_df()[2024]
    assert income["revenue"] == 47_257_997 and income["net_income"] == 7_395_749


def test_provenance_and_blank_cells(olo: SlovakCompany) -> None:
    details = olo.financials(start=2025).balance_sheet().details.set_index("item")
    assert details.loc["provisions", "concept"] == "ruz:P118+ruz:P136"
    assert details.loc["total_assets", "unit"] == "iso4217:EUR"
    assert str(details.loc["total_assets", "period_end"]) == "2025-12-31"
    income = olo.financials(start=2025).income_statement(include_empty=True).details.set_index("item")
    assert income.loc["net_income", "concept"] == "ruz:V061" and income.loc["income_tax", "sign"] == -1


def test_parse_report_rejects_other_documents_and_bad_shapes() -> None:
    assert parse_report({"idSablony": 709, "prilohy": [{"meno": "IFRS.pdf"}]}) is None
    short = {"idSablony": 687, "obsah": {"tabulky": [{"data": ["1"]}, {"data": []}, {"data": []}]}}
    assert parse_report(short) is None  # cells do not match the template: never misread
    micro: dict[str, Any] = {
        "idSablony": 687,
        "obsah": {
            "tabulky": [{"data": ["100", "90"] * 23}, {"data": ["100", "90"] * 22}, {"data": ["", "5"] * 38}]
        },
    }
    parsed = parse_report(micro)
    assert parsed is not None and parsed["values"]["2:24"] == [100.0, 90.0]
    assert parsed["values"]["3:38"] == [None, 5.0]


def test_ifrs_years_are_explained(olo: SlovakCompany, client: RuzClient) -> None:
    # A year filed as an IFRS PDF only has no form: no figures, and check() says why.
    olo.accounts()
    filing = next(f for f in olo.accounts() if f.fiscal_year == 2023)
    filing._form, filing._loaded = None, True
    issues = [str(i) for i in olo.financials(start=2023, end=2023).check()]
    assert any("filed as a document only" in i for i in issues)


def test_unknown_ico(client: RuzClient) -> None:
    from eurofin import CompanyNotFound

    with pytest.raises(CompanyNotFound, match="IČO"):
        SlovakCompany("12345678", client=client).financials()


def test_cli_and_mcp(olo: SlovakCompany, monkeypatch: pytest.MonkeyPatch, client: RuzClient) -> None:
    from typer.testing import CliRunner

    import eurofin.slovak
    from eurofin.cli import app

    from .test_mcp_server import call

    monkeypatch.setattr(eurofin.slovak, "RuzClient", lambda: client)
    result = CliRunner().invoke(
        app, ["show", "SK:00681300", "-s", "all", "--from", "2025"], env={"COLUMNS": "200"}
    )
    assert result.exit_code == 0, result.output
    assert "44.5" in result.output or "44,497" in result.output
    assert "Slovak statutory forms hold no cash flow statement" in result.output
    items = CliRunner().invoke(app, ["items", "--source", "sk", "-s", "balance"], env={"COLUMNS": "200"})
    assert "P118 + P136" in items.output
    error, payload = call("get_statement", {"company": "SK:00681300", "statement": "income", "years": 1})
    assert not error, payload
    assert payload["ico"] == ICO and payload["accounts"].startswith("statutory Slovak GAAP")
    rows = {r["item"]: r for r in payload["items"]}
    assert rows["revenue"]["values"]["2025"] == 44_497_217
    assert rows["revenue"]["label"] == "Net turnover (čistý obrat)"
