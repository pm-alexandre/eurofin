from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest
from typer.testing import CliRunner

from eurofin import __version__
from eurofin.cli import app
from eurofin.exceptions import SourceUnavailable
from eurofin.sources.xbrl_filings import XbrlFilingsClient

runner = CliRunner()


def test_version() -> None:
    result = runner.invoke(app, ["--version"])
    assert result.exit_code == 0
    assert f"eurofin {__version__}" in result.output


def test_items_lists_metrics_and_concepts() -> None:
    result = runner.invoke(app, ["items", "--statement", "income"])
    assert result.exit_code == 0
    assert "revenue" in result.output and "CostOfSales" in result.output
    assert "total_assets" not in result.output


def test_outage_is_a_network_error(cache_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def down(*_: object, **__: object) -> None:
        raise SourceUnavailable("filings.xbrl.org does not answer (ConnectError).")

    monkeypatch.setattr(XbrlFilingsClient, "_get", down)
    result = runner.invoke(app, ["show", "vinci"])
    assert result.exit_code == 2
    assert "Network error" in result.output and "does not answer" in result.output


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
    args = [
        "compare",
        "vinci",
        "bouygues",
        "eiffage",
        "-m",
        "revenue",
        "--years",
        "1",
        "-o",
        str(out),
        "--decimal",
        ".",
    ]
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


@pytest.fixture
def clipboard(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    copied: list[str] = []
    monkeypatch.setattr("eurofin.cli.copy_to_clipboard", copied.append)
    return copied


@pytest.mark.vcr
def test_show_year_range(cache_dir: Path) -> None:
    result = runner.invoke(app, ["show", "vinci", "--from", "2024", "--to", "2025"])
    assert result.exit_code == 0, result.output
    assert "2024" in result.output and "2025" in result.output
    assert "2023" not in result.output


@pytest.mark.vcr
def test_show_copy_for_a_french_spreadsheet(cache_dir: Path, clipboard: list[str]) -> None:
    args = ["show", "vinci", "--from", "2024", "--copy", "--millions", "--decimal", ","]
    result = runner.invoke(app, args)
    assert result.exit_code == 0, result.output
    assert "Copied to the clipboard" in result.output
    lines = clipboard[0].splitlines()
    assert lines[0] == "item\t2024\t2025"
    assert "revenue\t72459\t75372" in lines
    assert "eps_basic\t8,53\t8,76" in lines  # per-share values are never scaled


@pytest.mark.vcr
def test_show_csv_for_a_french_spreadsheet(cache_dir: Path, tmp_path: Path) -> None:
    out = tmp_path / "vinci.csv"
    result = runner.invoke(
        app, ["show", "vinci", "--from", "2024", "-o", str(out), "--millions", "--decimal", ","]
    )
    assert result.exit_code == 0, result.output
    text = out.read_text(encoding="utf-8-sig")
    assert text.startswith("item;2024;2025\n")
    assert "revenue;72459;75372\n" in text
    assert "eps_basic;8,53;8,76\n" in text


@pytest.mark.vcr
def test_compare_copy_with_year_range(cache_dir: Path, clipboard: list[str]) -> None:
    args = ["compare", "vinci", "-m", "revenue", "--from", "2024", "--copy", "--millions", "--decimal", "."]
    result = runner.invoke(app, args)
    assert result.exit_code == 0, result.output
    assert clipboard == ["company\t2024\t2025\nVINCI\t72459\t75372\n"]


def test_decimal_auto_follows_the_system(monkeypatch: pytest.MonkeyPatch) -> None:
    from eurofin import cli

    monkeypatch.setattr(cli.locale, "localeconv", lambda: {"decimal_point": ","})
    monkeypatch.setattr(cli.locale, "setlocale", lambda *a: "French_France.1252")
    assert cli._decimal_mark(cli.DecimalChoice.auto) == ","
    assert cli._decimal_mark(cli.DecimalChoice.dot) == "."


@pytest.mark.vcr
def test_search_by_ticker_and_us_hint() -> None:
    result = runner.invoke(app, ["search", "MC.PA"])
    assert result.exit_code == 0, result.output
    assert "IOG4E947OATN0KJYSD45" in result.output and "ticker MC" in result.output
    result = runner.invoke(app, ["search", "NVDA"])
    assert result.exit_code == 1
    assert "EdgarTools" in result.output


def test_amounts_scale_with_company_size() -> None:
    from eurofin.cli import _fmt, _scale

    assert _scale(pd.DataFrame({2024: [75_372e6]}, index=["revenue"]), set()) == (1e6, "millions")
    assert _scale(pd.DataFrame({2024: [994_267.0]}, index=["revenue"]), set()) == (1e3, "thousands")
    assert _scale(pd.DataFrame({2024: [83_215.0]}, index=["revenue"]), set()) == (1.0, "")
    assert _fmt(-400.0, False, 1e6) == "0"  # never "-0"
    assert _fmt(-1_500_000.0, False, 1e6) == "-2"


@pytest.mark.vcr
def test_show_full_income_statement(cache_dir: Path, tmp_path: Path) -> None:
    out = tmp_path / "vinci-full.xlsx"
    result = runner.invoke(
        app, ["show", "vinci", "--full", "-s", "all", "-o", str(out)], env={"COLUMNS": "160"}
    )
    assert result.exit_code == 0, result.output
    assert "Income statement (full)" in result.output
    assert "Profit or loss:" in result.output  # headings
    assert "-63,770" in result.output  # operating expense 2024, shown as a deduction like the report
    assert "8.53" in result.output
    sheets = pd.read_excel(out, sheet_name=None, index_col=0)
    assert sheets["balance"].loc["Total assets", 2024] == 129_491_000_000


@pytest.mark.vcr
def test_ratios_command(cache_dir: Path, tmp_path: Path) -> None:
    out = tmp_path / "ratios.xlsx"
    result = runner.invoke(app, ["ratios", "vinci", "-o", str(out)], env={"COLUMNS": "160"})
    assert result.exit_code == 0, result.output
    assert "operating_margin" in result.output and "12.1%" in result.output  # 2024
    assert "net_income / revenue" in result.output  # formulas are shown
    sheets = pd.read_excel(out, sheet_name=None, index_col=0)
    assert set(sheets) == {"ratios", "formulas", "details"}
    assert sheets["ratios"].loc["return_on_equity", 2024] == pytest.approx(4_863 / 29_947)


@pytest.mark.vcr
def test_compare_a_ratio(cache_dir: Path) -> None:
    result = runner.invoke(app, ["compare", "vinci", "-m", "net_margin", "-y", "1"], env={"COLUMNS": "160"})
    assert result.exit_code == 0, result.output
    assert "Net margin (net_income / revenue)" in result.output
    assert "7.0%" in result.output  # Vinci 2025


def test_items_lists_ratios() -> None:
    result = runner.invoke(app, ["items"], env={"COLUMNS": "160"})
    assert result.exit_code == 0, result.output
    assert "free_cash_flow" in result.output and "operating_income / revenue" in result.output
