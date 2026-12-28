from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

import pytest

from eurofin import AmbiguousCompany, Company, CompanyNotFound, NoFilingsFound


class FakeClient:
    """In-memory stand-in for XbrlFilingsClient (company resolution logic only)."""

    def __init__(self, entities: list[dict[str, str]], filings: list[dict[str, Any]] | None = None) -> None:
        self.entities = entities
        self.filings = filings or []

    def search_entities(self, name: str, country: str | None = None) -> list[dict[str, str]]:
        return [e for e in self.entities if name.casefold() in e["name"].casefold()]

    def get_entity(self, lei: str) -> dict[str, str] | None:
        return next((e for e in self.entities if e["lei"] == lei), None)

    def list_filings(self, lei: str) -> list[dict[str, Any]]:
        return self.filings

    def prefetch(self, reports: Any) -> None:
        pass

    def outdated_since(self, lei: str) -> datetime | None:
        return None


ENTITIES = [
    {"lei": "529900S21EQ1BO4ESM68", "name": "TotalEnergies SE"},
    {"lei": "969500TOTALXXXXXXX12", "name": "TOTAL GABON"},
    {"lei": "213800WFQ334R8UXUG83", "name": "VINCI"},
]


def company(query: str, **kw: Any) -> Company:
    return Company(query, client=FakeClient(ENTITIES, **kw))  # type: ignore[arg-type]


def test_name_is_case_insensitive() -> None:
    assert company("vinci").lei == "213800WFQ334R8UXUG83"


def test_lookup_by_lei() -> None:
    assert company("213800wfq334r8uxug83").name == "VINCI"


def test_exact_name_wins_over_partial_matches() -> None:
    assert company("totalenergies se").name == "TotalEnergies SE"


def test_ambiguous_name_lists_candidates() -> None:
    with pytest.raises(AmbiguousCompany) as exc:
        company("total")
    assert "TOTAL GABON" in str(exc.value) and "529900S21EQ1BO4ESM68" in str(exc.value)


def test_name_without_legal_form_picks_the_one_company() -> None:
    entities = [  # registered names, as on filings.xbrl.org
        {"lei": "259400C3GI6IVAOIM347", "name": "Centrum Medyczne ENEL - MED Spółka Akcyjna"},
        {"lei": "549300IVCJDWC3LR8F94", "name": "GENEL ENERGY PLC"},
        {"lei": "WOCMU6HCI0OJWNPRZS33", "name": "ENEL - SPA"},
        {"lei": "549300RIVY5EX8RCON76", "name": "FERRARI N.V."},
        {"lei": "984500Y7F9EB3DRC4406", "name": "FERRARI GROUP PLC"},
        {"lei": "549300WZEEMSSMZ1MP04", "name": "Sonaecom - S.G.P.S. S.A."},
        {"lei": "549300847SOBT7HY7R50", "name": "SONAE - SGPS, S.A."},
    ]

    def lookup(query: str) -> str:
        return Company(query, client=FakeClient(entities)).lei  # type: ignore[arg-type]

    assert lookup("Enel") == "WOCMU6HCI0OJWNPRZS33"
    assert lookup("ferrari") == "549300RIVY5EX8RCON76"
    assert lookup("Sonae") == "549300847SOBT7HY7R50"
    twins = [*entities, {"lei": "815600FERRARIXXXXX12", "name": "Ferrari S.p.A."}]
    with pytest.raises(AmbiguousCompany):  # two companies are just "Ferrari": never guess
        Company("Ferrari", client=FakeClient(twins))  # type: ignore[arg-type]


def test_swedish_legal_forms() -> None:
    entities = [  # registered names, as on filings.xbrl.org
        {"lei": "5299000EAMGGBEYP7J33", "name": "Volvo Car AB"},
        {"lei": "549300HGV012CNC8JD22", "name": "Aktiebolaget Volvo"},
        {"lei": "549300VEBQPHRZBKUX38", "name": "Investor Aktiebolag"},
        {"lei": "74370058ZYOB0GIYUT38", "name": "Investors House Oyj"},
        {"lei": "5299001W91BFWSUOVD63", "name": "ERICSSON NIKOLA TESLA d.d."},
        {"lei": "549300W9JLPW15XIFM52", "name": "Telefonaktiebolaget LM Ericsson"},
    ]

    def lookup(query: str) -> str:
        return Company(query, client=FakeClient(entities)).lei  # type: ignore[arg-type]

    assert lookup("Volvo") == "549300HGV012CNC8JD22"  # AB Volvo; Volvo Cars is "Volvo Car"
    assert lookup("Volvo Car") == "5299000EAMGGBEYP7J33"
    assert lookup("Investor") == "549300VEBQPHRZBKUX38"
    with pytest.raises(AmbiguousCompany):  # neither name is just "Ericsson": never guess
        Company("Ericsson", client=FakeClient(entities))  # type: ignore[arg-type]


def test_not_found_suggests_close_names() -> None:
    with pytest.raises(CompanyNotFound) as exc:
        company("Totalenergy")
    assert exc.value.suggestions == ["TotalEnergies SE", "TOTAL GABON"]


def test_filings_keep_latest_version_per_period() -> None:
    filings = [
        {"id": "1", "period_end": "2024-12-31", "date_added": "2025-03-01", "json_url": "/a.json"},
        {"id": "2", "period_end": "2024-12-31", "date_added": "2025-04-01", "json_url": "/b.json"},
        {"id": "3", "period_end": "2023-12-31", "date_added": "2024-03-01", "json_url": "/c.json"},
        {"id": "4", "period_end": "2022-12-31", "date_added": "2023-03-01", "json_url": None},
    ]
    assert [f.id for f in company("vinci", filings=filings).filings()] == ["2", "3"]


def test_no_filings_raises_helpful_error() -> None:
    with pytest.raises(NoFilingsFound, match="VINCI"):
        company("vinci").financials()


@pytest.mark.vcr
def test_end_to_end_vinci(cache_dir: Path) -> None:
    """Real API calls (recorded cassette) + reports from the trimmed fixtures cache."""
    vinci = Company("Vinci")
    assert vinci.lei == "213800WFQ334R8UXUG83"
    income = vinci.financials(years=3).income_statement().to_df()
    assert income.columns.tolist() == [2023, 2024, 2025]
    assert income.loc["revenue", 2025] == pytest.approx(75_372_000_000)


@pytest.mark.vcr
def test_search_by_country_recorded() -> None:
    from eurofin.sources.xbrl_filings import XbrlFilingsClient

    assert XbrlFilingsClient().search_entities("eiffage", country="FR") == [
        {"lei": "969500OQXKE5WDM9M994", "name": "EIFFAGE"}
    ]


@pytest.mark.vcr
@pytest.mark.parametrize("query", ["L'Oréal", "L\u2019Oréal", "l'oreal"])
def test_accents_and_apostrophes_are_ignored(query: str) -> None:
    # filings.xbrl.org stores "L'OREAL" without accent; users type it with one.
    assert Company(query).name == "L'OREAL"


@pytest.mark.vcr
def test_query_without_accent_finds_accented_name() -> None:
    # The source stores "DISEÑO" with its tilde; a query typed without it must still match.
    assert Company("Industria de Diseno Textil").name == "INDUSTRIA DE DISEÑO TEXTIL, S.A."


def test_fold_name() -> None:
    from eurofin.sources.xbrl_filings import ascii_name, fold_name

    assert ascii_name("Société Générale") == "Societe Generale"
    assert ascii_name("L\u2019Oréal") == "L'Oreal"
    assert fold_name("HERMÈS") == fold_name("hermes")
