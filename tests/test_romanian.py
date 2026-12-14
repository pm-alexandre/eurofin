"""Romanian companies (ANAF key figures): the web service is mocked with real responses.

Fixtures: ANAF's answers for SN Nuclearelectrica SA (CUI 10874881), fiscal years 2019-2025, saved
on 14 December 2026. Hand-checked against Nuclearelectrica's audited individual financial
statements for 2022 (published on nuclearelectrica.ro): net profit 2,764,423,452 RON for 2022 and
1,036,261,626 RON for 2021, equal to ANAF's net profit (I18) to the leu.
"""

from __future__ import annotations

import json
import math
from datetime import date, timedelta
from pathlib import Path

import httpx
import pytest

from eurofin import RomanianCompany
from eurofin.cache import DiskCache
from eurofin.danish import parse_national_id
from eurofin.exceptions import NoFilingsFound
from eurofin.french import open_company
from eurofin.sources import anaf
from eurofin.sources.anaf import AnafClient, normalise_cui, parse_bilant

FIXTURES = Path(__file__).parent / "fixtures" / "anaf"
CUI = "10874881"


def anaf_service(requests: list[httpx.Request]) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        assert str(request.url).startswith(anaf.API)
        cui, year = request.url.params["cui"], request.url.params["an"]
        path = FIXTURES / f"{cui}-{year}.json"
        if path.exists():
            return httpx.Response(200, content=path.read_bytes())
        return httpx.Response(
            200, json={"an": int(year), "cui": int(cui), "deni": "", "caen": 0, "den_caen": "", "i": []}
        )

    return httpx.MockTransport(handler)


@pytest.fixture(autouse=True)
def fixed_years(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(anaf, "_MIN_INTERVAL", 0.0)
    monkeypatch.setattr(AnafClient, "latest_year", lambda self: 2025)


def client_for(tmp_path: Path, requests: list[httpx.Request] | None = None) -> AnafClient:
    http = httpx.Client(transport=anaf_service(requests if requests is not None else []))
    return AnafClient(cache=DiskCache(tmp_path), http=http)


def test_fiscal_codes() -> None:
    assert normalise_cui("RO 160796") == "160796"
    assert normalise_cui("ro10874881") == "10874881"
    for bad in ("160797", "0160796", "RO", "12345678901"):
        with pytest.raises(ValueError, match="Romanian fiscal code"):
            normalise_cui(bad)
    assert parse_national_id("RO:RO 10874881") == ("RO", CUI)
    assert parse_national_id("10874881", "RO") == ("RO", CUI)
    assert parse_national_id("552081317") is None  # a bare 9-digit number stays a SIREN elsewhere
    assert isinstance(open_company(f"RO:{CUI}"), RomanianCompany)


def test_statements_match_the_audited_accounts(tmp_path: Path) -> None:
    company = RomanianCompany(CUI, client=client_for(tmp_path))
    assert company.name == "SN NUCLEARELECTRICA SA"
    fin = company.financials(start=2021, end=2022)
    income = fin.income_statement().to_df()
    assert income.loc["net_income", 2022] == 2_764_423_452  # audited individual statements 2022
    assert income.loc["net_income", 2021] == 1_036_261_626
    assert income.loc["total_expenses", 2022] < 0  # published positive, shown negative
    assert (
        income.loc["profit_before_tax", 2022]
        == income.loc["total_income", 2022] + income.loc["total_expenses", 2022]
    )
    balance = fin.balance_sheet().to_df()
    funding = balance.loc[["total_liabilities", "deferred_income", "provisions", "total_equity"]].sum()
    assert (balance.loc["total_assets"] - funding).abs().max() <= 1
    details = fin.income_statement().details.set_index(["item", "fiscal_year"])
    assert details.loc[("net_income", 2022), "concept"] == "ro:I18-ro:I19"
    assert details.loc[("net_income", 2022), "unit"] == "iso4217:RON"
    assert balance_concept(fin, "total_assets") == "ro:I1+ro:I2+ro:I6"
    assert fin.check() == []
    assert fin.cash_flow().to_df().empty
    assert company.employees(start=2021, end=2022).to_dict() == {2021: 2002.0, 2022: 2221.0}
    assert not math.isnan(fin.ratios().to_df().loc["net_margin", 2022])


def balance_concept(fin: object, item: str) -> str:
    details = fin.balance_sheet().details  # type: ignore[attr-defined]
    return str(details[details["item"] == item]["concept"].iloc[0])


def test_latest_years_history_and_missing_years(tmp_path: Path) -> None:
    company = RomanianCompany(CUI, client=client_for(tmp_path))
    assert [f.fiscal_year for f in company.annual_accounts(3)] == [2025, 2024, 2023]
    history = company.facts("net_income")
    assert history.index.tolist() == list(range(2019, 2026))
    assert history.loc[2022, "value"] == 2_764_423_452
    with pytest.raises(NoFilingsFound, match="2019 onwards"):
        RomanianCompany("160796", client=client_for(tmp_path)).financials()


def test_cache_and_refresh(tmp_path: Path) -> None:
    requests: list[httpx.Request] = []
    client = client_for(tmp_path, requests)
    assert client.accounts(CUI, 2022) is not None and client.accounts("160796", 2022) is None
    assert len(requests) == 2
    client.accounts(CUI, 2022)
    client.accounts("160796", 2022)
    assert len(requests) == 2  # both answers cached, the empty one too
    cache = DiskCache(tmp_path)
    stale = cache.get("ro1-160796-2022")
    assert stale is not None
    stale["fetched"] = (date.today() - timedelta(days=8)).isoformat()
    cache.set("ro1-160796-2022", stale)
    client.accounts("160796", 2022)
    assert len(requests) == 3  # a year not published a week ago is asked again


def test_parse_bilant() -> None:
    raw = json.loads((FIXTURES / f"{CUI}-2022.json").read_text(encoding="utf-8"))
    accounts = parse_bilant(raw)
    assert accounts is not None and accounts.year == 2022 and accounts.caen == "3511"
    assert accounts.indicators["I18"] == 2_764_423_452 and len(accounts.indicators) == 20
    assert parse_bilant({**raw, "i": []}) is None


def test_cli_and_mcp(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from typer.testing import CliRunner

    import eurofin.romanian
    from eurofin.cli import app

    from .test_mcp_server import call

    client = client_for(tmp_path)
    monkeypatch.setattr(eurofin.romanian, "AnafClient", lambda: client)
    runner = CliRunner()
    result = runner.invoke(
        app, ["show", f"RO:{CUI}", "-s", "income", "--from", "2022", "--to", "2022"], env={"COLUMNS": "200"}
    )
    assert result.exit_code == 0, result.output
    assert "2,764" in result.output
    result = runner.invoke(app, ["items", "--source", "ro"], env={"COLUMNS": "200"})
    assert result.exit_code == 0 and "I18-I19" in result.output
    result = runner.invoke(app, ["search", "dacia", "--source", "ro"])
    assert result.exit_code == 1 and "fiscal code" in result.output
    error, payload = call(
        "get_statement", {"company": f"RO:{CUI}", "statement": "income", "start_year": 2022, "end_year": 2022}
    )
    assert not error, payload
    assert payload["cui"] == CUI
    rows = {r["item"]: r for r in payload["items"]}
    assert rows["net_income"]["values"]["2022"] == 2_764_423_452


def test_screen_every_company(tmp_path: Path) -> None:
    """Ranking from ANAF's bulk file: a sample of 21 real rows of fiscal 2024 (Dacia, OMV Petrom...)."""
    import pandas as pd

    from eurofin import screen

    sample = pd.read_csv(FIXTURES / "bulk-2024.csv", dtype={"CAEN": "string"})
    (tmp_path / "ro").mkdir()
    sample.to_csv(tmp_path / "ro" / "accounts-2024.csv.gz", index=False, compression="gzip")
    posted: list[list[dict[str, object]]] = []

    def names(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == anaf.NAMES_API and request.method == "POST"
        batch = json.loads(request.content)
        posted.append(batch)
        known = {
            1590082: ("OMV PETROM SA", "PERSOANA JURIDICA"),
            160796: ("AUTOMOBILE-DACIA SA", "PERSOANA JURIDICA"),
            11201891: ("A SOLE TRADER PLACEHOLDER", "PERSOANA FIZICA AUTORIZATA"),
        }
        found = [
            {
                "date_generale": {
                    "cui": e["cui"],
                    "denumire": known[e["cui"]][0],
                    "forma_organizare": known[e["cui"]][1],
                }
            }
            for e in batch
            if e["cui"] in known
        ]
        return httpx.Response(200, json={"found": found, "notFound": []})

    client = AnafClient(cache=DiskCache(tmp_path), http=httpx.Client(transport=httpx.MockTransport(names)))
    top = screen("RO", "revenue", year=2024, top=3, ro_client=client)
    assert top["company"].tolist() == [
        "OMV PETROM SA",
        "AUTOMOBILE-DACIA SA",
        "CUI 11201891",
    ]  # no person's name
    assert top["value"].tolist() == [29_692_697_896.0, 27_814_242_258.0, 24_494_231_229.0]
    assert top["id"].tolist() == ["RO:1590082", "RO:160796", "RO:11201891"]
    assert set(top["currency"]) == {"RON"} and set(top["concept"]) == {"ro:I13"}
    assert len(posted) == 1 and len(posted[0]) == 3

    losses = screen("RO", "net_income", year=2024, top=2, ascending=True, ro_client=client)
    assert losses["value"].tolist() == [-1_825_805_226.0, -1_615_521_090.0]
    assert set(losses["concept"]) == {"ro:I18-ro:I19"}  # profit 0, loss filled in
    margin = screen("RO", "net_margin", year=2024, top=1, min_revenue=1e9, ro_client=client)
    assert margin["id"].tolist() == ["RO:10874881"] and margin["value"].iloc[0] == pytest.approx(
        1_708_188_496 / 4_680_533_991
    )
    with pytest.raises(ValueError, match="consolidated"):
        screen("RO", "revenue", year=2024, consolidated=True, ro_client=client)
    cars = screen("RO", "revenue", year=2024, top=5, sector="29", ro_client=client)
    assert cars["id"].tolist() == ["RO:160796", "RO:6488696"]  # Dacia, Ford: CAEN 2910
    oil = screen("RO", "revenue", year=2024, sector="06", ro_client=client)  # "610" in the file is 0610
    assert oil["id"].tolist() == ["RO:1590082"]
    assert screen("RO", "revenue", year=2024, sector="61", ro_client=client)["id"].tolist() == ["RO:9010105"]
    with pytest.raises(ValueError, match="only the Romanian"):
        screen("EE", "revenue", sector="29")
    with pytest.raises(ValueError, match="1 to 4 digits"):
        screen("RO", "revenue", sector="car", ro_client=client)
