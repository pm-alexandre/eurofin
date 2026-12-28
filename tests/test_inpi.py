"""INPI client, parsing and French statements, offline (simulated API responses).

The layouts follow INPI's technical documentation (v5, June 2025). Mappings are also checked
against real filings in ``test_inpi_real.py``.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

import httpx
import pytest

from eurofin import AmbiguousCompany, FrenchCompany
from eurofin.cache import DiskCache
from eurofin.sources.inpi import InpiAccounts, InpiClient, InpiError, normalise_siren, parse_amount
from eurofin.sources.recherche_entreprises import FrenchCompanySearch

SIREN = "123456789"


def amount(value: float | None) -> str:
    if value is None:
        return ""
    return f"{'-' if value < 0 else ''}{abs(int(value)):015d}"


def entry(
    id_: str,
    closing: str,
    kind: str,
    pages: dict[int, dict[str, dict[str, float | None]]],
    *,
    code_saisie: str = "00",
    confidentiality: str = "0",
    months: str = "12",
    filed: str = "2024-05-01",
    deleted: bool = False,
) -> dict[str, Any]:
    """A ``bilansSaisis`` entry shaped like the documented API response."""
    return {
        "siren": SIREN,
        "denomination": "ACME",
        "dateDepot": filed,
        "confidentiality": "Public",
        "deleted": deleted,
        "id": f" {id_}",  # the documented examples carry stray spaces
        "bilanSaisi": {
            "bilan": {
                "identite": {
                    "siren": SIREN,
                    "dateClotureExercice": closing,
                    "dureeExerciceN": months,
                    "dateDepot": filed,
                    "codeSaisie": code_saisie,
                    "codeTypeBilan": kind,
                    "codeDevise": "EUR",
                    "codeConfidentialite": confidentiality,
                    "infoTraitement": "",
                    "denomination": "ACME",
                },
                "detail": {
                    "pages": [
                        {
                            "numero": page,
                            "liasses": [
                                {"code": code, **{m: amount(cols.get(m)) for m in ("m1", "m2", "m3", "m4")}}
                                for code, cols in lines.items()
                            ],
                        }
                        for page, lines in pages.items()
                    ]
                },
            }
        },
        "dateCloture": closing,
        "typeBilan": kind,
    }


COMPLETE_2023 = {
    1: {"BJ": {"m1": 900, "m2": 300, "m3": 600, "m4": 550}, "CF": {"m3": 150, "m4": 90},
        "CJ": {"m3": 400, "m4": 380}, "CO": {"m1": 1300, "m2": 300, "m3": 1000, "m4": 930}},
    2: {"DA": {"m1": 100, "m2": 100}, "DL": {"m1": 450, "m2": 420}, "DR": {"m1": 50, "m2": 40},
        "EC": {"m1": 500, "m2": 470}, "EE": {"m1": 1000, "m2": 930}},
    3: {"FJ": {"m1": 1500, "m2": 500, "m3": 2000, "m4": 1800}, "FR": {"m3": 2100, "m4": 1900},
        "FY": {"m3": 400, "m4": 380}, "FZ": {"m3": 160, "m4": 150}, "GG": {"m3": 120, "m4": 100},
        "GP": {"m3": 5, "m4": 4}, "GU": {"m3": 15, "m4": 12}, "GV": {"m3": -10, "m4": -8}},
    4: {"HI": {"m1": 3, "m2": 1}, "HJ": {"m1": 2, "m2": 0}, "HK": {"m1": 30, "m2": 25},
        "HN": {"m1": 81, "m2": 68}},
}  # fmt: skip

SIMPLIFIED_2022 = {
    1: {"044": {"m3": 500}, "084": {"m3": 80}, "096": {"m3": 300}, "110": {"m3": 800}, "120": {"m3": 50},
        "142": {"m3": 300}, "154": {"m3": 20}, "176": {"m3": 480}, "180": {"m3": 800}},
    2: {"209": {"m1": 200}, "210": {"m1": 1000}, "214": {"m1": 300}, "218": {"m1": 400}, "232": {"m1": 1750},
        "250": {"m1": 350}, "252": {"m1": 140}, "270": {"m1": 90}, "280": {"m1": 2}, "294": {"m1": 9},
        "306": {"m1": 20}, "310": {"m1": 60}},
}  # fmt: skip


class FakeInpi:
    """Simulated INPI API: records requests, answers login and attachments."""

    def __init__(self, entries: list[dict[str, Any]], *, expire_first_token: bool = False) -> None:
        self.entries = entries
        self.requests: list[httpx.Request] = []
        self.logins = 0
        self.expire_first_token = expire_first_token

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if request.url.path == "/api/sso/login":
            body = json.loads(request.content)
            if body != {"username": "me@example.com", "password": "secret"}:
                return httpx.Response(401, json={"message": "Invalid credentials"})
            self.logins += 1
            return httpx.Response(200, json={"token": f"token-{self.logins}", "user": {"id": 1}})
        if request.headers.get("Authorization") != f"Bearer token-{self.logins}":
            return httpx.Response(401)
        if self.expire_first_token and self.logins == 1:
            return httpx.Response(401)
        if request.url.path == f"/api/companies/{SIREN}/attachments":
            return httpx.Response(200, json={"actes": [], "bilans": [], "bilansSaisis": self.entries})
        return httpx.Response(404)


def make_client(tmp_path: Path, fake: FakeInpi, password: str = "secret") -> InpiClient:
    http = httpx.Client(base_url="https://inpi.test", transport=httpx.MockTransport(fake))
    return InpiClient("me@example.com", password, cache=DiskCache(tmp_path), http=http)


def test_parse_amount_and_siren() -> None:
    assert parse_amount("-000000001127414") == -1_127_414
    assert parse_amount("000000000001220") == 1220
    assert parse_amount("") is None
    assert normalise_siren("123 456 789") == SIREN
    assert normalise_siren("12345678900012") == SIREN
    with pytest.raises(ValueError):
        normalise_siren("12345")


def test_login_and_listing(tmp_path: Path) -> None:
    fake = FakeInpi(
        [entry("a", "2023-12-31", "C", COMPLETE_2023), entry("old", "2022-12-31", "C", {}, deleted=True)]
    )
    accounts = make_client(tmp_path, fake).list_accounts(SIREN)
    assert [a.id for a in accounts] == ["a"]  # deleted documents are dropped
    assert fake.requests[1].headers["Authorization"] == "Bearer token-1"
    assert DiskCache(tmp_path).get("inpi-a") is not None


def test_siren_unknown_to_the_register(tmp_path: Path) -> None:
    from eurofin import CompanyNotFound

    with pytest.raises(CompanyNotFound, match="999999999"):
        make_client(tmp_path, FakeInpi([])).list_accounts("999999999")


def test_expired_token_triggers_one_new_login(tmp_path: Path) -> None:
    fake = FakeInpi([entry("a", "2023-12-31", "C", COMPLETE_2023)], expire_first_token=True)
    assert len(make_client(tmp_path, fake).list_accounts(SIREN)) == 1
    assert fake.logins == 2


def test_missing_or_refused_credentials_explain_what_to_do(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("INPI_USERNAME", raising=False)
    monkeypatch.delenv("INPI_PASSWORD", raising=False)
    with pytest.raises(InpiError, match="INPI_USERNAME"):
        InpiClient(cache=DiskCache(tmp_path)).list_accounts(SIREN)
    with pytest.raises(InpiError, match="refused the login"):
        make_client(tmp_path, FakeInpi([]), password="wrong").list_accounts(SIREN)


def test_credentials_never_appear_in_repr(tmp_path: Path) -> None:
    assert "secret" not in repr(make_client(tmp_path, FakeInpi([])))


def french_company(tmp_path: Path, entries: list[dict[str, Any]]) -> FrenchCompany:
    return FrenchCompany(SIREN, client=make_client(tmp_path, FakeInpi(entries)))


def test_complete_accounts(tmp_path: Path) -> None:
    fin = french_company(tmp_path, [entry("a", "2023-12-31", "C", COMPLETE_2023)]).financials()
    income = fin.income_statement().to_df()[2023]
    assert income["revenue"] == 2000  # FJ, total column (France + export)
    assert income["employee_expenses"] == -560  # FY + FZ, shown as an expense
    assert income["income_tax"] == -30
    assert income["financial_result"] == -10
    assert income["net_income"] == 81
    balance = fin.balance_sheet().to_df()[2023]
    assert balance["total_assets"] == 1000  # net, not gross
    assert balance["total_equity"] == 450
    assert balance["cash"] == 150
    details = fin.income_statement().details.set_index("item")
    assert details.loc["employee_expenses", "concept"] == "cerfa:FY+cerfa:FZ"
    assert str(details.loc["revenue", "period_start"]) == "2023-01-01"
    assert fin.check() == []
    assert fin.cash_flow().to_df().empty  # French statutory accounts have no cash flow statement


def test_simplified_accounts_do_not_count_export_twice(tmp_path: Path) -> None:
    fin = french_company(tmp_path, [entry("s", "2022-12-31", "S", SIMPLIFIED_2022)]).financials()
    income = fin.income_statement().to_df()[2022]
    assert income["revenue"] == 1700  # 210 + 214 + 218; 209 is "of which export"
    assert income["finance_costs"] == -9
    assert "financial_result" not in income.index  # no such line on simplified forms
    assert fin.balance_sheet().to_df()[2022]["total_equity_and_liabilities"] == 800


def test_blank_boxes_count_as_nil_but_no_box_gives_nan(tmp_path: Path) -> None:
    # Like Michelin 2024: wages and social charges reported together on line FY, FZ left blank.
    pages = {3: {"FY": {"m3": 2712}}, 4: {"HN": {"m1": 10}}}
    income = french_company(tmp_path, [entry("a", "2023-12-31", "C", pages)]).financials().income_statement()
    assert income.to_df().loc["employee_expenses", 2023] == -2712
    assert income.details.set_index("item").loc["employee_expenses", "concept"] == "cerfa:FY"
    assert "revenue" not in income.to_df().index  # FJ not reported at all: NaN, row dropped


def test_confidential_and_not_keyed_accounts_are_explained(tmp_path: Path) -> None:
    entries = [
        entry("c24", "2024-12-31", "C", COMPLETE_2023, confidentiality="2"),
        entry("c23", "2023-12-31", "C", {}, code_saisie="4"),
        entry("c22", "2022-06-30", "C", COMPLETE_2023, months="18"),
    ]
    fin = french_company(tmp_path, entries).financials(start=2022)
    assert math.isnan(fin.income_statement(include_empty=True).to_df().loc["revenue", 2024])
    assert fin.balance_sheet().to_df().loc["total_assets", 2024] == 1000  # balance sheet still public
    notes = [str(i) for i in fin.check()]
    assert "2024: income statement not published (confidential)" in notes
    assert "2023: INPI did not key in the figures: not detailed (only totals and subtotals)" in notes
    assert "2022: the fiscal year lasts 18 months, not 12" in notes


def test_keyed_in_refiling_wins_over_an_unkeyed_one(tmp_path: Path) -> None:
    entries = [
        entry("late", "2023-12-31", "C", {}, code_saisie="9", filed="2024-09-01"),
        entry("good", "2023-12-31", "C", COMPLETE_2023, filed="2024-05-01"),
        entry("conso", "2023-12-31", "K", COMPLETE_2023),
    ]
    company = french_company(tmp_path, entries)
    assert [a.id for a in company.annual_accounts()] == ["good"]


def test_name_search_lists_homonyms_with_their_siren(tmp_path: Path) -> None:
    def search_api(request: httpx.Request) -> httpx.Response:
        results = [
            {
                "siren": "111111111",
                "nom_complet": "ACME",
                "siege": {"libelle_commune": "LYON", "code_postal": "69001"},
            },
            {
                "siren": "222222222",
                "nom_complet": "ACME",
                "siege": {"libelle_commune": "NANTES", "code_postal": "44000"},
            },
        ]
        return httpx.Response(200, json={"results": results})

    search = FrenchCompanySearch(
        http=httpx.Client(base_url="https://s.test", transport=httpx.MockTransport(search_api))
    )
    with pytest.raises(AmbiguousCompany) as info:
        FrenchCompany("acme", client=make_client(tmp_path, FakeInpi([])), search=search)
    assert "ACME · 69001 · LYON (SIREN 111111111)" in str(info.value)


def test_accounts_parse_documented_example() -> None:
    # Values from INPI's documentation example (page 2, liabilities, "m1" = year N).
    acc = InpiAccounts.from_api(entry("x", "2021-12-31", "C", {2: {"DL": {"m1": -1_062_901}}}))
    assert acc.amount(2, "DL", "m1") == -1_062_901
    assert acc.fiscal_year == 2021 and acc.months == 12 and acc.id == "x"


@pytest.fixture
def fake_inpi(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> FakeInpi:
    """Every InpiClient created by the library talks to the simulated API."""
    fake = FakeInpi(
        [
            entry("a", "2023-12-31", "C", COMPLETE_2023),
            entry("b", "2024-12-31", "C", COMPLETE_2023, confidentiality="2"),
        ]
    )
    monkeypatch.setattr("eurofin.french.InpiClient", lambda: make_client(tmp_path, fake))
    return fake


def test_cli_show_by_siren(fake_inpi: FakeInpi) -> None:
    from typer.testing import CliRunner

    from eurofin.cli import app

    result = CliRunner().invoke(app, ["show", SIREN, "-s", "balance", "--decimal", "."])
    assert result.exit_code == 0, result.output
    assert "ACME" in result.output and "total_assets" in result.output
    result = CliRunner().invoke(app, ["show", SIREN])
    assert "2024: income statement not published (confidential)" in result.output


def test_cli_items_lists_cerfa_lines() -> None:
    from typer.testing import CliRunner

    from eurofin.cli import app

    result = CliRunner().invoke(app, ["items", "--source", "inpi", "-s", "income"], env={"COLUMNS": "200"})
    assert result.exit_code == 0, result.output
    assert "FY + FZ" in result.output and "250 + 252" in result.output


def test_mcp_statement_for_a_french_company(fake_inpi: FakeInpi) -> None:
    from .test_mcp_server import call

    error, payload = call("get_statement", {"company": SIREN, "statement": "income", "years": 2})
    assert not error, payload
    assert payload["siren"] == SIREN and "lei" not in payload
    assert payload["accounts"] == "French GAAP statutory accounts"
    revenue = next(i for i in payload["items"] if i["item"] == "revenue")
    assert revenue["values"]["2023"] == 2000
    assert revenue["label"] == "Revenue (chiffre d'affaires net)"
    assert revenue["xbrl_concepts"] == ["cerfa:FJ"]
    assert payload["source"] == [f"https://data.inpi.fr/entreprises/{SIREN}"]
    assert "2024: income statement not published (confidential)" in payload["warnings"]


def test_compare_french_company(fake_inpi: FakeInpi) -> None:
    from eurofin import compare

    table = compare([SIREN], "cash", start=2023, end=2024)
    assert table.loc["ACME", 2023] == 150


def test_name_search_puts_large_companies_first(tmp_path: Path) -> None:
    """Like "michelin": the API returns small homonyms first and large companies further down."""
    requests: list[httpx.Request] = []

    def search_api(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        cgem = {
            "siren": "855200887",
            "nom_complet": "COMPAGNIE GENERALE DES ETABLISSEMENTS MICHELIN (CGEM)",
            "nom_raison_sociale": "COMPAGNIE GENERALE DES ETABLISSEMENTS MICHELIN",
            "sigle": "CGEM",
            "categorie_entreprise": "GE",
            "finances": {"2024": {"ca": 27_193_000_000}, "2025": {"ca": 25_992_000_000}},
        }
        unrelated = {"siren": "552049447", "nom_complet": "SOCIETE NATIONALE SNCF",
                     "categorie_entreprise": "GE",
                     "finances": {"2025": {"ca": 43_354_000_000}}}  # fmt: skip
        sci = {"siren": "424622884", "nom_complet": "MICHELIN", "nom_raison_sociale": "MICHELIN"}
        large = request.url.params.get("categorie_entreprise") == "GE,ETI"
        return httpx.Response(200, json={"results": [unrelated, cgem] if large else [sci, cgem]})

    search = FrenchCompanySearch(
        http=httpx.Client(base_url="https://s.test", transport=httpx.MockTransport(search_api))
    )
    assert [m["siren"] for m in search.search("michelin")] == ["855200887", "424622884", "552049447"]
    assert all(r.url.params["est_entrepreneur_individuel"] == "false" for r in requests)  # no sole traders

    client = make_client(tmp_path, FakeInpi([]))
    assert FrenchCompany("cgem", client=client, search=search).siren == "855200887"
    with pytest.raises(AmbiguousCompany) as info:  # a small "MICHELIN" is never picked over the group
        FrenchCompany("michelin", client=client, search=search)
    assert info.value.matches[0][0] == "855200887"
    assert "revenue 25,992 M€" in info.value.matches[0][1]


def test_cli_small_company_in_readable_units(fake_inpi: FakeInpi) -> None:
    import warnings

    from typer.testing import CliRunner

    from eurofin.cli import app

    with warnings.catch_warnings():
        warnings.simplefilter("error", FutureWarning)  # pandas concat of empty frames
        result = CliRunner().invoke(app, ["show", SIREN, "-s", "all"])
    assert result.exit_code == 0, result.output
    assert "Income statement (EUR)" in result.output  # amounts in euros, not rows of 0 in millions
    assert "2,000" in result.output and "-0" not in result.output
    assert "French statutory accounts have no cash flow statement" in result.output


def test_compare_flags_mixed_kinds_of_accounts(fake_inpi: FakeInpi) -> None:
    from eurofin import compare
    from eurofin.french import mixed_accounts_warning

    table = compare([SIREN], "revenue", years=1)
    assert table.attrs["accounts"] == {"ACME": "statutory"}
    assert mixed_accounts_warning(table.attrs["accounts"]) is None
    warning = mixed_accounts_warning({"VINCI": "consolidated", "ACME": "statutory"})
    assert warning is not None and "ACME" in warning and "consolidated" in warning


def test_compare_keeps_a_group_and_its_parent_company_apart(
    fake_inpi: FakeInpi, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A listed group and its parent company (SIREN) can share one name: both rows are kept."""
    import pandas as pd

    from eurofin import Company, compare
    from eurofin.company import Financials
    from eurofin.statements import Statement

    group = object.__new__(Company)
    group.lei, group.name = "LEI", "ACME"
    monkeypatch.setattr(Company, "outage_notes", lambda self: [])
    income = pd.DataFrame({2023: [5000.0]}, index=pd.Index(["revenue"], name="item"))
    statement = Statement("income", "ACME", income, pd.DataFrame())
    builder = lambda kind, company, filings, include_empty=False: statement  # noqa: E731
    monkeypatch.setattr(Company, "financials", lambda self, *a, **k: Financials("ACME", [], builder=builder))
    table = compare([group, SIREN], "revenue", start=2023, end=2023)
    assert table.loc["ACME (consolidated)", 2023] == 5000
    assert table.loc["ACME (statutory)", 2023] == 2000
    assert table.attrs["accounts"] == {"ACME (consolidated)": "consolidated", "ACME (statutory)": "statutory"}


def test_ratios_of_french_statutory_accounts(fake_inpi: FakeInpi) -> None:
    from .test_mcp_server import call

    error, payload = call("get_ratios", {"company": SIREN, "years": 2})
    assert not error, payload
    assert payload["accounts"] == "statutory"
    names = [r["ratio"] for r in payload["ratios"]]
    assert "free_cash_flow" not in names and "current_ratio" not in names
    roe = next(r for r in payload["ratios"] if r["ratio"] == "return_on_equity")
    assert roe["formula"] == "net_income / total_equity"


def test_compare_refuses_a_ratio_french_accounts_cannot_give(fake_inpi: FakeInpi) -> None:
    from eurofin import compare

    with pytest.raises(ValueError, match="not available for statutory"):
        compare([SIREN], "free_cash_flow", start=2023, end=2024)
