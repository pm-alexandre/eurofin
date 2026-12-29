"""Opening any company by name: "LV:lidl", or a bare name that no listed company bears."""

from __future__ import annotations

from typing import Any

import httpx
import pytest

import eurofin._lookup as lookup
import eurofin.find
import eurofin.french as french
from eurofin import AmbiguousCompany, CompanyNotFound, EurofinError, LatvianCompany, SourceUnavailable
from eurofin import open_company as open_any
from eurofin.sources.ruz import RuzClient

LIDL = {"company": "Lidl Latvija SIA", "id": "LV:40203023760", "country": "LV", "status": "active"}


def row(company: str, id_: str, status: str = "active") -> dict[str, str]:
    return {"company": company, "id": id_, "country": id_[:2], "status": status, "details": ""}


@pytest.fixture
def registries(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """Every registry is empty; tests fill in what they need."""
    found: dict[str, Any] = {code: [] for code in eurofin.find.FIND_SOURCES}

    def search(code: str) -> Any:
        def run(name: str, limit: int) -> list[dict[str, str]]:
            if isinstance(found[code], Exception):
                raise found[code]
            return list(found[code])[:limit]

        return run

    monkeypatch.setattr(eurofin.find, "_SEARCHES", {code: search(code) for code in found})
    monkeypatch.setattr(lookup, "_default_sources", lambda: ["listed", "FI", "LV", "EE"])
    return found


@pytest.fixture
def listed(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, str | None]]:
    """No listed company matches; returns the listed lookups made."""
    calls: list[tuple[str, str | None]] = []

    def missing(query: str, *, country: str | None = None, client: Any = None) -> None:
        calls.append((query, country))
        raise CompanyNotFound(query)

    monkeypatch.setattr(french, "Company", missing)
    return calls


def test_country_and_name(registries: dict[str, Any], listed: list[Any]) -> None:
    registries["LV"] = [LIDL]
    company = open_any("LV:lidl")
    assert isinstance(company, LatvianCompany) and company.regcode == "40203023760"
    assert open_any("lidl", source="lv").regcode == "40203023760"  # type: ignore[union-attr]
    assert listed == []  # a country prefix asks that country's registry only


def test_numbers_still_work_and_typos_are_not_names(registries: dict[str, Any]) -> None:
    assert open_any("LV:40203023760").regcode == "40203023760"  # type: ignore[union-attr]
    with pytest.raises(ValueError, match="not a Latvian registration number"):
        open_any("LV:4020302376")
    with pytest.raises(ValueError, match="says LV but country='EE'"):
        open_any("LV:lidl", country="EE")


def test_exact_name_wins_over_longer_ones(
    registries: dict[str, Any], caplog: pytest.LogCaptureFixture
) -> None:
    registries["NO"] = [
        row("DELTA VINMONOPOLET", "NO:996277720"),
        row("Aktieselskapet Vinmonopolet", "NO:817209882"),
    ]
    assert lookup.national_id("NO", "vinmonopolet") == "NO:817209882"
    assert "read as Aktieselskapet Vinmonopolet" in caplog.text


def test_several_companies_are_listed_never_guessed(registries: dict[str, Any]) -> None:
    registries["LV"] = [
        row('SIA "RIMI LATVIA"', "LV:40003053029"),
        row('SIA "RIMI BALTIC"', "LV:40003592957"),
        row("SIA Rimis", "LV:40203619493"),
        row("Rimi SIA", "LV:40000000000", "closed"),
    ]
    with pytest.raises(AmbiguousCompany) as caught:
        open_any("LV:rimi")
    assert [key for key, _ in caught.value.matches] == ["LV:40003053029", "LV:40003592957"]
    assert "(id LV:40003053029)" in str(caught.value)


def test_unknown_name_and_registry_without_names(registries: dict[str, Any]) -> None:
    with pytest.raises(CompanyNotFound, match="No company found for 'zzz'"):
        open_any("LV:zzz")
    with pytest.raises(EurofinError, match="Romania's registry has no name search"):
        open_any("RO:lidl")


def test_country_without_registry_searches_its_listed_companies(listed: list[Any]) -> None:
    with pytest.raises(CompanyNotFound):
        open_any("ES:inditex")
    assert listed == [("inditex", "ES")]


def test_bare_name_of_one_unlisted_company(
    registries: dict[str, Any], listed: list[Any], caplog: pytest.LogCaptureFixture
) -> None:
    registries["LV"] = [LIDL]
    assert open_any("lidl").regcode == "40203023760"  # type: ignore[union-attr]
    assert listed == [("lidl", None)]  # listed companies come first
    assert "not a listed company: read as Lidl Latvija SIA" in caplog.text


def test_bare_name_borne_in_several_countries(registries: dict[str, Any], listed: list[Any]) -> None:
    registries["LV"] = [LIDL]
    registries["EE"] = [row("Lidl Eesti OÜ", "EE:14131773", "Registrisse kantud")]
    with pytest.raises(AmbiguousCompany, match="2 companies match 'lidl'"):
        open_any("lidl")


def test_a_registry_down_prevents_choosing(registries: dict[str, Any], listed: list[Any]) -> None:
    registries["LV"], registries["FI"] = [LIDL], RuntimeError("down")
    with pytest.raises(AmbiguousCompany, match="1 company matches"):
        open_any("lidl")


def test_country_option_falls_back_to_the_registry(registries: dict[str, Any], listed: list[Any]) -> None:
    registries["LV"] = [LIDL]
    assert open_any("lidl", country="LV").regcode == "40203023760"  # type: ignore[union-attr]
    assert listed == [("lidl", "LV")]


def test_not_found_stays_not_found(registries: dict[str, Any], listed: list[Any]) -> None:
    registries["LV"] = [LIDL]
    with pytest.raises(CompanyNotFound):
        open_any("zzz")
    with pytest.raises(CompanyNotFound):  # an unknown LEI is not a name
        open_any("213800WFQ334R8UXUG99")
    with pytest.raises(CompanyNotFound):
        open_any("lidl", listed_only=True)


def test_ticker_of_a_us_company_keeps_its_explanation(
    registries: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    def us(query: str, **_: Any) -> None:
        raise CompanyNotFound(query, hint="AAPL is the ticker of Apple")

    monkeypatch.setattr(french, "Company", us)
    registries["LV"] = [row("AAPL SIA", "LV:40203023760")]
    with pytest.raises(CompanyNotFound, match="ticker of Apple"):
        open_any("AAPL")


def test_outage_lists_unlisted_companies_without_opening_one(
    registries: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    def down(query: str, **_: Any) -> None:
        raise SourceUnavailable("filings.xbrl.org does not answer.")

    monkeypatch.setattr(french, "Company", down)
    registries["LV"] = [LIDL]
    for kwargs in ({}, {"country": "LV"}):
        with pytest.raises(SourceUnavailable, match=r"Lidl Latvija SIA \(id LV:40203023760\)"):
            open_any("lidl", **kwargs)  # type: ignore[arg-type]


def slovak_entry(ico: str, *names: tuple[str, str | None], **extra: Any) -> dict[str, Any]:
    return {
        "identifiers": [{"value": ico}],
        "fullNames": [{"value": n, **({"validTo": end} if end else {})} for n, end in names],
        "sourceRegister": {"value": {"value": "Obchodný register"}},
        "establishment": "2000-01-01",
        **extra,
    }


def test_slovak_names_come_from_the_register_of_legal_persons(monkeypatch: pytest.MonkeyPatch) -> None:
    # Shape and names of api.statistics.sk/rpo/v1/search, December 2026.
    results = [
        slovak_entry("35790563", ("Lidl Holding Slovenská republika, s.r.o.", None)),
        slovak_entry(
            "35793783",
            ("Lidl Slovenská republika, v.o.s.", "2024-02-29"),
            ("Lidl Slovenská republika, s.r.o.", None),
        ),
        slovak_entry("31385940", ("LIDL SERVIS s.r.o.", "2002-12-15"), ("SENES, spol. s r.o.", None)),
        slovak_entry("11111111", ("Lidl Old s.r.o.", None), termination="2010-01-01"),
        slovak_entry(
            "53397444",
            ("Nadácia Lidl", None),
            sourceRegister={"value": {"value": "Register nadácií"}},
        ),
    ]
    answers = [httpx.Response(429), httpx.Response(200, json={"results": results})]
    monkeypatch.setattr("eurofin.sources.ruz._NAMES_PAUSE", 0.0)
    http = httpx.Client(transport=httpx.MockTransport(lambda request: answers.pop(0)))
    found = RuzClient(http=http).search("lidl")
    assert [(r["ico"], r["status"]) for r in found] == [
        ("35793783", "active"),
        ("35790563", "active"),
        ("11111111", "closed"),
    ]
