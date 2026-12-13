"""Long history of one line item (`Company.facts`, `FrenchCompany.facts`), offline.

Ahold Delhaize: five real annual reports (fiscal 2021-2025) trimmed in the fixtures. Net sales
checked by hand against the annual reports: EUR 75,601 million (2021), 86,984 million (2022).
"""

from __future__ import annotations

import json
import math
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from eurofin import Company, FrenchCompany, NoFilingsFound
from tests.test_annual_selection import AHOLD, AHOLD_FILINGS, OfflineClient
from tests.test_inpi import COMPLETE_2023, entry, french_company
from tests.test_mcp_server import call

runner = CliRunner()


def ahold(cache_dir: Path, filings: list[tuple[str, str]] = AHOLD_FILINGS) -> Company:
    return Company(AHOLD, client=OfflineClient(cache_dir, ahold=filings))


def test_every_annual_report_is_used(cache_dir: Path) -> None:
    history = ahold(cache_dir).facts("revenue")
    assert history.index.tolist() == [2021, 2022, 2023, 2024, 2025]
    assert history.index.name == "fiscal_year"
    assert history.loc[2021, "value"] == 75_601_000_000
    assert history.loc[2022, "value"] == 86_984_000_000
    assert history.columns.tolist() == ["value", "unit", "concept", "period_start", "period_end", "filing_id"]
    assert history.loc[2022, "filing_id"] == "4415"  # 52-week year closing on 1 January 2023
    assert history.loc[2022, "period_end"] == date(2023, 1, 1)
    assert set(history["unit"]) == {"iso4217:EUR"}
    assert history.loc[2022, "concept"].startswith("ifrs-full:")
    assert history.attrs == {
        "company": "Ahold Delhaize",
        "metric": "revenue",
        "label": "Revenue",
        "accounts": "consolidated",
    }


def test_history_matches_the_statements(cache_dir: Path) -> None:
    company = ahold(cache_dir)
    history = company.facts("total_assets")
    balance = company.financials(years=5).balance_sheet().to_df().loc["total_assets"]
    assert history["value"].to_dict() == balance.to_dict()


def test_missing_years_are_nan_never_filled(cache_dir: Path) -> None:
    without_2022 = [f for f in AHOLD_FILINGS if f[0] != "4415"]
    history = ahold(cache_dir, without_2022).facts("revenue")
    assert history.index.tolist() == [2021, 2022, 2023, 2024, 2025]
    assert math.isnan(history.loc[2022, "value"])
    assert history.loc[2022, "filing_id"] is None  # no report at all, not "item not reported"
    assert history.loc[2022, "concept"] is None


def test_year_range_includes_years_without_reports(cache_dir: Path) -> None:
    history = ahold(cache_dir).facts("net_income", start=2019, end=2022)
    assert history.index.tolist() == [2019, 2020, 2021, 2022]
    assert history["value"].isna().tolist() == [True, True, False, False]


def test_item_not_reported_keeps_the_filing(cache_dir: Path) -> None:
    history = ahold(cache_dir).facts("gross_profit")
    for year, row in history.iterrows():
        assert row["filing_id"] is not None, year  # every year has a report
        assert math.isnan(row["value"]) == (row["concept"] is None)


@pytest.mark.parametrize(
    ("metric", "message"),
    [
        ("revenu", "Did you mean: revenue"),
        ("operating_margin", "is a ratio"),
        ("cash", "not a line item of consolidated accounts"),  # French GAAP only
    ],
)
def test_bad_metrics(cache_dir: Path, metric: str, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        ahold(cache_dir).facts(metric)


def test_bad_metric_fails_before_any_download(cache_dir: Path) -> None:
    client = OfflineClient(cache_dir, ahold=AHOLD_FILINGS)
    with pytest.raises(ValueError):
        Company(AHOLD, client=client).facts("operating_margin")
    assert client.downloaded == []


def test_reversed_range_and_empty_range(cache_dir: Path) -> None:
    with pytest.raises(ValueError, match="after end"):
        ahold(cache_dir).facts("revenue", start=2025, end=2021)
    with pytest.raises(NoFilingsFound):
        ahold(cache_dir).facts("revenue", start=2010, end=2015)


def test_french_company_history(tmp_path: Path) -> None:
    entries = [
        entry("c23", "2023-12-31", "C", COMPLETE_2023),
        entry("c21", "2021-12-31", "C", COMPLETE_2023),
        entry("c24", "2024-12-31", "C", COMPLETE_2023, confidentiality="2"),  # income confidential
    ]
    company: FrenchCompany = french_company(tmp_path, entries)
    history = company.facts("revenue")
    assert history.index.tolist() == [2021, 2022, 2023, 2024]
    assert history.loc[2023, "value"] == 2000
    assert history.loc[2023, "concept"] == "cerfa:FJ"
    assert history.loc[2023, "unit"] == "iso4217:EUR"
    assert math.isnan(history.loc[2022, "value"]) and history.loc[2022, "filing_id"] is None
    assert math.isnan(history.loc[2024, "value"]) and history.loc[2024, "filing_id"] == "c24"
    assert history.attrs["accounts"] == "statutory"


def test_cli_history(cache_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from eurofin import cli

    monkeypatch.setattr(cli, "open_company", lambda *a, **k: ahold(cache_dir))
    out = tmp_path / "ahold.json"
    result = runner.invoke(cli.app, ["history", "ahold", "revenue", "-o", str(out)])
    assert result.exit_code == 0, result.output
    assert "Ahold Delhaize — Revenue (EUR millions)" in result.output
    assert "75,601" in result.output and "86,984" in result.output
    assert "4415" in result.output  # provenance: the filing of each year
    records: list[dict[str, Any]] = json.loads(out.read_text(encoding="utf-8"))
    assert [r["fiscal_year"] for r in records] == [2021, 2022, 2023, 2024, 2025]
    assert records[0]["value"] == 75_601_000_000


def test_cli_history_csv_in_millions(
    cache_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from eurofin import cli

    monkeypatch.setattr(cli, "open_company", lambda *a, **k: ahold(cache_dir))
    out = tmp_path / "ahold.csv"
    args = ["history", "ahold", "revenue", "--from", "2021", "--to", "2022", "-o", str(out)]
    result = runner.invoke(cli.app, [*args, "--millions", "--decimal", "."])
    assert result.exit_code == 0, result.output
    lines = out.read_text(encoding="utf-8-sig").splitlines()
    assert lines[0].startswith("fiscal_year,revenue,unit,concept")
    assert lines[1].startswith("2021,75601,iso4217:EUR")


def test_cli_history_unknown_metric_fails_fast() -> None:
    from eurofin import cli

    result = runner.invoke(cli.app, ["history", "vinci", "revenu"])
    assert result.exit_code == 1
    assert "Did you mean: revenue" in result.output


def test_mcp_get_history(cache_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from eurofin import mcp_server

    monkeypatch.setattr(mcp_server, "open_company", lambda *a, **k: ahold(cache_dir, AHOLD_FILINGS[:2]))
    error, payload = call(
        "get_history", {"company": "Ahold Delhaize", "metric": "revenue", "start_year": 2022}
    )
    assert not error, payload
    assert payload["values"] == {"2022": None, "2023": None, "2024": 89_356_000_000, "2025": 92_352_000_000}
    first = payload["provenance"][0]
    assert first == {
        "fiscal_year": 2022,
        "value": None,
        "unit": None,
        "concept": None,
        "period_start": None,
        "period_end": None,
        "filing_id": None,
    }
    assert payload["provenance"][-1]["filing_id"] == "23719"
    assert payload["accounts"] == "consolidated"


def test_mcp_get_history_rejects_ratios() -> None:
    error, message = call("get_history", {"company": "Vinci", "metric": "operating_margin"})
    assert error
    assert "is a ratio" in message
