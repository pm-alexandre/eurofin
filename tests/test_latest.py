"""The latest reports filed on filings.xbrl.org."""

from __future__ import annotations

import json
from datetime import date
from typing import Any

import httpx
import pandas as pd
import pytest

from eurofin import latest_filings
from eurofin.latest import LATEST_COLUMNS
from eurofin.sources.xbrl_filings import BASE_URL, XbrlFilingsClient


@pytest.mark.vcr
def test_latest_reports_of_one_country_and_year() -> None:
    frame = latest_filings("FR", year=2025, limit=5)
    assert frame.columns.tolist() == LATEST_COLUMNS and len(frame) == 5
    assert set(frame["country"]) == {"FR"} and set(frame["fiscal_year"]) == {2025}
    assert frame["period_end"].between(date(2025, 3, 1), date(2026, 2, 28)).all()
    assert frame["added"].is_monotonic_decreasing
    assert frame["lei"].str.len().eq(20).all() and frame["company"].notna().all()
    assert frame["viewer_url"].str.startswith("https://filings.xbrl.org/").all()


def _page(number: int, ids: list[int], last: bool) -> dict[str, Any]:
    data = [
        {
            "type": "filing",
            "id": str(i),
            "attributes": {
                "period_end": "2025-12-31",
                "country": "DK",
                "date_added": f"2026-03-{30 - i:02d} 10:00:00",
                "viewer_url": f"/x/{i}/viewer.html",
                "json_url": f"/x/{i}.json",
                "error_count": 0,
            },
            "relationships": {"entity": {"data": {"type": "entity", "id": f"e{i}"}}},
        }
        for i in ids
    ]
    included = [
        {"type": "entity", "id": f"e{i}", "attributes": {"name": f"COMPANY {i}", "identifier": f"{i:020d}"}}
        for i in ids
    ]
    links = {} if last else {"next": f"/api/filings?page[number]={number + 1}"}
    return {"data": data, "included": included, "links": links}


def test_pages_are_read_until_the_limit(tmp_path: Any) -> None:
    seen: list[dict[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        params = dict(request.url.params)
        seen.append(params)
        number = int(params["page[number]"])
        ids = {1: [1, 2], 2: [3, 4], 3: [5]}[number]
        return httpx.Response(200, json=_page(number, ids, last=number == 3))

    http = httpx.Client(base_url=BASE_URL, transport=httpx.MockTransport(handler))
    client = XbrlFilingsClient(http=http)
    frame = latest_filings("dk", year=2025, limit=3, client=client)
    assert frame["company"].tolist() == ["COMPANY 1", "COMPANY 2", "COMPANY 3"]
    assert frame["lei"].iloc[2] == "00000000000000000003"
    assert frame["viewer_url"].iloc[0] == "https://filings.xbrl.org/x/1/viewer.html"
    assert len(seen) == 2 and seen[0]["filter[country]"] == "DK"
    assert json.loads(seen[0]["filter"]) == [
        {"name": "period_end", "op": "ge", "val": "2025-03-01"},
        {"name": "period_end", "op": "le", "val": "2026-02-28"},
    ]
    everything = latest_filings(limit=50, client=client)
    assert len(everything) == 5 and "filter" not in seen[-1]
    with pytest.raises(ValueError, match="at least 1"):
        latest_filings(limit=0, client=client)


def test_leap_year_closing_dates_are_included(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, Any] = {}

    def fake(self: XbrlFilingsClient, **kwargs: Any) -> list[dict[str, Any]]:
        captured.update(kwargs)
        return []

    monkeypatch.setattr(XbrlFilingsClient, "recent_filings", fake)
    assert latest_filings(year=2027).empty
    assert captured["period_to"] == "2028-02-29"


def test_cli_and_mcp(monkeypatch: pytest.MonkeyPatch, tmp_path: Any) -> None:
    from typer.testing import CliRunner

    import eurofin.cli
    import eurofin.mcp_server
    from eurofin.cli import app

    from .test_mcp_server import call

    frame = pd.DataFrame(
        [
            {
                "company": "SODEXO",
                "lei": "969500LCBOG12HXPYM84",
                "country": "FR",
                "period_end": date(2026, 8, 31),
                "fiscal_year": 2026,
                "added": date(2026, 11, 4),
                "errors": 0,
                "viewer_url": "https://filings.xbrl.org/v.html",
                "filing_id": "27916",
            }
        ],
        columns=LATEST_COLUMNS,
    )
    monkeypatch.setattr(eurofin.cli, "latest_filings", lambda *a, **k: frame)
    monkeypatch.setattr(eurofin.mcp_server, "_latest_filings", lambda *a, **k: frame)
    target = tmp_path / "latest.csv"
    result = CliRunner().invoke(app, ["latest", "-c", "FR", "-o", str(target)], env={"COLUMNS": "200"})
    assert result.exit_code == 0, result.output
    assert "SODEXO" in result.output and "969500LCBOG12HXPYM84" in result.output
    assert pd.read_csv(target)["lei"].tolist() == ["969500LCBOG12HXPYM84"]
    error, rows = call("latest_filings", {"country": "FR"})
    assert not error and rows[0]["period_end"] == "2026-08-31" and rows[0]["lei"] == "969500LCBOG12HXPYM84"
