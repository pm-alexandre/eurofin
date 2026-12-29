"""One search across listed companies and national registries (sources replaced by fakes)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import httpx
import pytest

import eurofin.find
from eurofin import find_company
from eurofin.find import FIND_COLUMNS, _matches
from eurofin.sources.ur import UrClient


def fake(rows: list[dict[str, str]]) -> Any:
    return lambda name, limit: rows[:limit]


@pytest.fixture
def sources(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    searches = {
        "listed": fake(
            [
                {
                    "company": "Aktsiaselts Tallink Grupp",
                    "id": "529900QRMWAKKR3L9W75",
                    "country": "",
                    "details": "listed",
                }
            ]
        ),
        "FR": fake([]),
        "DK": fake([{"company": "Tallink DK ApS", "id": "DK:12345678", "country": "DK", "details": ""}]),
        "FI": fake([{"company": "Tallink Silja Oy", "id": "FI:0114296-7", "country": "FI", "details": ""}]),
        "LV": fake(
            [{"company": "AS Tallink Latvija", "id": "LV:40003781531", "country": "LV", "details": ""}]
        ),
        "EE": fake(
            [{"company": "Aktsiaselts Tallink Grupp", "id": "EE:10238429", "country": "EE", "details": ""}]
        ),
    }
    monkeypatch.setattr(eurofin.find, "_SEARCHES", searches)
    return searches


def test_every_source_listed_first(sources: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(eurofin.find, "_default_sources", lambda: ["listed", "FR", "FI", "LV", "EE"])
    found = find_company("tallink")
    assert list(found.columns) == FIND_COLUMNS
    assert found["id"].tolist() == ["529900QRMWAKKR3L9W75", "FI:0114296-7", "LV:40003781531", "EE:10238429"]
    assert found["source"].iloc[0].startswith("listed")
    assert found.attrs["errors"] == {}


def test_a_failing_source_does_not_hide_the_others(sources: dict[str, Any]) -> None:
    def down(name: str, limit: int) -> list[dict[str, str]]:
        raise RuntimeError("registry unreachable")

    sources["FI"] = down
    found = find_company("tallink", sources=["fi", "lv"])
    assert found["id"].tolist() == ["LV:40003781531"]
    assert found.attrs["errors"] == {"FI": "registry unreachable"}


def test_default_sources(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("CVR_USERNAME", raising=False)
    monkeypatch.delenv("CH_API_KEY", raising=False)
    monkeypatch.setattr(eurofin.find.AriregisterClient, "has_register", lambda self: False)
    monkeypatch.setattr(eurofin.find.StatecClient, "has_data", lambda self: False)
    assert eurofin.find._default_sources() == ["listed", "FR", "FI", "LV", "NO", "BE", "SK"]
    monkeypatch.setenv("CVR_USERNAME", "user")
    monkeypatch.setenv("CVR_PASSWORD", "secret")
    monkeypatch.setattr(eurofin.find.AriregisterClient, "has_register", lambda self: True)
    monkeypatch.setattr(eurofin.find.StatecClient, "has_data", lambda self: True)
    assert eurofin.find._default_sources() == ["listed", "FR", "DK", "FI", "LV", "NO", "BE", "SK", "EE", "LU"]


def test_errors_and_matching() -> None:
    with pytest.raises(ValueError, match="Unknown source"):
        find_company("tallink", sources=["SE"])
    with pytest.raises(ValueError, match="part of the company name"):
        find_company("  ", sources=["LV"])
    assert _matches("tallink silja", "TALLINK SILJA OY") and not _matches("tallink", "Viking Line")
    assert _matches("sodexo", "Sodexo Oy") and _matches("ÄÄNI", "Aani Oy")
    assert not _matches("tallink", "Metallinkiillotus Oy", whole_words=True)


def test_latvian_sole_traders_are_not_listed() -> None:
    records = [
        {
            "regcode": 40003781531,
            "name": "AS Tallink Latvija",
            "type": "AS",
            "type_text": "Akciju sabiedrība",
        },
        {"regcode": 12345678901, "name": "IK Tallink", "type": "IK", "type_text": "Individuālais komersants"},
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"success": True, "result": {"records": records}})

    client = UrClient(http=httpx.Client(transport=httpx.MockTransport(handler)))
    assert [r["regcode"] for r in client.search("tallink")] == ["40003781531"]


def test_cli_and_mcp(sources: dict[str, Any], tmp_path: Path) -> None:
    from typer.testing import CliRunner

    from eurofin.cli import app

    from .test_mcp_server import call

    result = CliRunner().invoke(
        app, ["find", "tallink", "--in", "listed", "--in", "EE"], env={"COLUMNS": "200"}
    )
    assert result.exit_code == 0, result.output
    assert "529900QRMWAKKR3L9W75" in result.output and "EE:10238429" in result.output
    assert "LV:" not in result.output
    error, payload = call("find_company", {"name": "tallink", "sources": ["LV"]})
    assert not error and payload["matches"][0]["id"] == "LV:40003781531"
    assert payload["failed_sources"] == {}
