from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest
from typer.testing import CliRunner

from eurofin.cli import app

runner = CliRunner()


def test_version() -> None:
    result = runner.invoke(app, ["--version"])
    assert result.exit_code == 0
    assert "eurofin 0.1.0" in result.output


def test_items_lists_metrics_and_concepts() -> None:
    result = runner.invoke(app, ["items", "--statement", "income"])
    assert result.exit_code == 0
    assert "revenue" in result.output and "CostOfSales" in result.output
    assert "total_assets" not in result.output


def test_unknown_metric_suggests_and_fails_without_network() -> None:
    result = runner.invoke(app, ["compare", "vinci", "--metric", "revenu"])
    assert result.exit_code == 1
    assert "Did you mean: revenue" in result.output


@pytest.mark.vcr
def test_show_vinci_income(cache_dir: Path) -> None:
    result = runner.invoke(app, ["show", "vinci"])
    assert result.exit_code == 0, result.output
    assert "VINCI" in result.output
    assert "72,459" in result.output  # revenue 2024, in EUR millions
    assert "8.53" in result.output  # basic EPS 2024, in EUR


@pytest.mark.vcr
def test_show_all_to_excel(cache_dir: Path, tmp_path: Path) -> None:
    out = tmp_path / "vinci.xlsx"
    result = runner.invoke(app, ["show", "vinci", "--statement", "all", "--output", str(out)])
    assert result.exit_code == 0, result.output
    sheets = pd.read_excel(out, sheet_name=None, index_col=0)
    assert set(sheets) == {"income", "balance", "cash_flow", "details"}
    assert sheets["balance"].loc["total_assets", 2024] == 129_491_000_000


@pytest.mark.vcr
def test_show_all_rejects_csv(cache_dir: Path, tmp_path: Path) -> None:
    result = runner.invoke(app, ["show", "vinci", "-s", "all", "-o", str(tmp_path / "x.csv")])
    assert result.exit_code == 1
    assert ".xlsx" in result.output


@pytest.mark.vcr
def test_compare_three_companies(cache_dir: Path, tmp_path: Path) -> None:
    out = tmp_path / "cmp.csv"
    args = ["compare", "vinci", "bouygues", "eiffage", "--metric", "revenue", "--years", "1", "-o", str(out)]
    result = runner.invoke(app, args)
    assert result.exit_code == 0, result.output
    table = pd.read_csv(out, index_col="company")
    assert table.loc["VINCI", "2025"] == 75_372_000_000
    assert table.loc["BOUYGUES", "2024"] == 56_752_000_000
    assert table.loc["EIFFAGE", "2023"] == 22_369_000_000


@pytest.mark.vcr
def test_ambiguous_company_lists_choices() -> None:
    result = runner.invoke(app, ["show", "total"])
    assert result.exit_code == 1
    assert "TotalEnergies SE" in result.output and "529900S21EQ1BO4ESM68" in result.output


@pytest.mark.vcr
def test_check_consistent_company(cache_dir: Path) -> None:
    result = runner.invoke(app, ["check", "vinci"])
    assert result.exit_code == 0, result.output
    assert "no inconsistency found" in result.output


@pytest.mark.vcr
def test_check_reports_published_inconsistency(cache_dir: Path) -> None:
    result = runner.invoke(app, ["check", "IOG4E947OATN0KJYSD45", "--years", "2"])
    assert result.exit_code == 3, result.output
    assert "2023: net income = group share + non-controlling interests is off" in result.output


@pytest.mark.vcr
def test_show_prints_data_quality_warnings(cache_dir: Path) -> None:
    result = runner.invoke(app, ["show", "IOG4E947OATN0KJYSD45", "--years", "2"])
    assert result.exit_code == 0, result.output
    assert "Data quality warnings" in result.output


@pytest.mark.vcr
def test_company_without_filings_explains_coverage() -> None:
    result = runner.invoke(app, ["show", "529900D6BF99LW9R2E68"])  # SAP SE
    assert result.exit_code == 1
    assert "German" in result.output and "coverage" in result.output


@pytest.mark.vcr
def test_search() -> None:
    result = runner.invoke(app, ["search", "eiffage"])
    assert result.exit_code == 0
    assert "969500OQXKE5WDM9M994" in result.output
