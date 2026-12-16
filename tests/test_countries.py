"""Country codes, `eurofin countries` and `eurofin help` (offline)."""

from __future__ import annotations

import pytest
from typer.testing import CliRunner

from eurofin import countries
from eurofin.cli import _GUIDE, app
from eurofin.countries import COUNTRIES, country, normalise_country
from eurofin.danish import SUPPORTED_COUNTRIES, parse_national_id
from eurofin.mcp_server import list_countries
from eurofin.sources.inpi import is_siren

runner = CliRunner()


def test_codes_are_iso_with_eu_aliases() -> None:
    assert normalise_country(" fr ") == "FR"
    assert normalise_country("UK") == "GB" and normalise_country("el") == "GR"
    with pytest.raises(ValueError, match="ISO 3166-1 alpha-2"):
        normalise_country("France")
    assert country("Luxembourg") is country("lu")
    assert country("US") is None
    assert parse_national_id("UK:445790") == parse_national_id("445790", "uk") == ("GB", "00445790")


def test_registries_match_the_lookup_rules() -> None:
    registries = {c.code for c in COUNTRIES if c.registry}
    assert registries == set(SUPPORTED_COUNTRIES)
    assert len({c.code for c in COUNTRIES}) == len(COUNTRIES)
    for c in COUNTRIES:
        if c.code == "FR":
            assert c.example is not None and is_siren(c.example)
        elif c.registry:
            assert c.example is not None and parse_national_id(c.example) is not None, c.code
        else:
            assert c.note, c.code  # say why the other companies are not covered
    table = countries()
    assert table.loc["DK", "registry_example"] == "DK:54562519"
    assert not table.loc["DE", "listed"]
    assert [row["code"] for row in list_countries()] == list(table.index)


def test_countries_command() -> None:
    result = runner.invoke(app, ["countries"])
    assert result.exit_code == 0
    assert "LU:B10807" in result.output and "Germany" in result.output
    one = runner.invoke(app, ["countries", "uk"])
    assert one.exit_code == 0
    assert "eurofin show GB:02897158" in one.output and "--source gb" in one.output
    assert "--country FR" in runner.invoke(app, ["countries", "france"]).output
    unknown = runner.invoke(app, ["countries", "XX"])
    assert unknown.exit_code == 1 and "eurofin countries" in unknown.output


def test_help_lists_every_command() -> None:
    result = runner.invoke(app, ["help"])
    assert result.exit_code == 0
    listed = {command.split()[0] for _, commands in _GUIDE for command, _ in commands}
    registered = {c.name or (c.callback.__name__ if c.callback else "") for c in app.registered_commands}
    assert registered - {"help"} == listed
    assert "eurofin countries" in result.output
