"""growth(): change between two fiscal years, as an amount and in %."""

from __future__ import annotations

import math
from datetime import date
from pathlib import Path
from typing import Any

import pandas as pd
import pytest
from typer.testing import CliRunner

from eurofin import growth
from eurofin.cli import _growth_texts, app
from eurofin.mcp_server import compare_companies


def compared(rows: dict[str, list[float]], years: list[int], **attrs: Any) -> pd.DataFrame:
    table = pd.DataFrame(rows, index=years, dtype=float).T
    table.index.name = "company"
    table.attrs.update({"metric": "revenue", "currencies": {}, "periods": {}, **attrs})
    return table


# Sales in EUR filed with the Estonian e-Business Register (reports 1649800, 3392425 for Selver).
SELVER = [471_176_000.0, 601_873_000.0, 622_002_000.0]
GROSSI = [157_196_258.0, 207_650_574.0, 288_225_723.0]


def test_amount_and_percentage_since_a_year() -> None:
    table = compared({"Selver AS": SELVER, "OG ELEKTRA": GROSSI}, [2019, 2022, 2025])
    since_2019 = growth(table, start=2019)
    assert since_2019["change"].tolist() == [150_826_000.0, 131_029_465.0]
    assert since_2019["change_pct"].round(3).tolist() == [0.320, 0.834]
    since_2022 = growth(table, start=2022)
    assert since_2022["change"].tolist() == [20_129_000.0, 80_575_149.0]
    assert set(since_2022["start_year"]) == {2022} and set(since_2022["end_year"]) == {2025}


def test_starts_the_same_year_for_every_company() -> None:
    table = compared({"A": [math.nan, 10, 20, 30], "B": [5, 10, 15, math.nan]}, [2021, 2022, 2023, 2024])
    result = growth(table)
    assert (result["start_year"].iloc[0], result["end_year"].iloc[0]) == (2022, 2023)
    assert result["change_pct"].tolist() == [1.0, 0.5]
    # A year asked for is kept: the company without a figure stays empty, never shifted.
    asked = growth(table, start=2021, end=2023)
    assert math.isnan(asked.loc["A", "change"]) and asked.loc["B", "change_pct"] == 2.0


def test_no_percentage_from_a_loss_or_zero() -> None:
    result = growth(compared({"Loss": [-10, 5], "Zero": [0, 5]}, [2024, 2025]))
    assert result["change"].tolist() == [15, 5]
    assert result["change_pct"].isna().all()


def test_ratios_give_a_difference_only() -> None:
    result = growth(compared({"A": [0.030, 0.017]}, [2019, 2025], metric="net_margin"))
    assert result["change"].iloc[0] == pytest.approx(-0.013)
    assert math.isnan(result["change_pct"].iloc[0])


def test_currency_or_length_of_year_that_changed() -> None:
    table = compared(
        {"Euro adopted": [100, 13], "Short first year": [40, 100], "53 weeks": [100, 110]},
        [2022, 2023],
        currencies={"Euro adopted": ["EUR", "HRK"]},
        periods={"Short first year": {2022: 147, 2023: 365}, "53 weeks": {2022: 364, 2023: 371}},
    )
    result = growth(table)
    assert result["change"].isna().tolist() == [True, True, False]


def test_history_has_one_row_per_year() -> None:
    # Lidl Latvija: its first fiscal year ran from October 2016 to February 2017.
    frame = pd.DataFrame(
        {
            "value": [1.0, 100.0, 150.0],
            "unit": ["iso4217:EUR"] * 3,
            "period_start": [date(2016, 10, 5), date(2017, 3, 1), date(2018, 3, 1)],
            "period_end": [date(2017, 2, 28), date(2018, 2, 28), date(2019, 2, 28)],
        },
        index=pd.Index([2016, 2017, 2018], name="fiscal_year"),
    )
    frame.attrs["metric"] = "revenue"
    assert growth(frame, start=2016).loc[2017:, "change"].isna().all()
    since_2017 = growth(frame)  # the short first year is not the default start
    assert since_2017.index.tolist() == [2017, 2018]
    assert since_2017["change_pct"].tolist() == [0.0, 0.5]


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [({"start": 2010}, "No figures for 2010"), ({"start": 2025}, "two different years")],
)
def test_impossible_years_are_explained(kwargs: dict[str, int], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        growth(compared({"A": [1, 2]}, [2024, 2025]), **kwargs)


def test_no_shared_year_and_other_tables() -> None:
    with pytest.raises(ValueError, match="No year with a figure for every company"):
        growth(compared({"A": [1, math.nan], "B": [math.nan, 1]}, [2024, 2025]))
    with pytest.raises(ValueError, match="reads the tables"):
        growth(pd.DataFrame({2024: [1.0]}))


def test_growth_from_a_tiny_start_is_shown_as_a_multiple() -> None:
    grown = growth(compared({"A": [2, 112], "B": [2, 3]}, [2024, 2025]))
    assert _growth_texts(grown, "amount", 1.0)["%"].tolist() == ["×56", "+50.0%"]


def test_command_line_and_mcp(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    table = compared(
        {"Selver AS": SELVER, "OG ELEKTRA": GROSSI, "New": [math.nan, -1e6, 1e6]},
        [2019, 2022, 2025],
        accounts={},
    )
    monkeypatch.setattr("eurofin.cli.compare", lambda *args, **kwargs: table)
    output = tmp_path / "growth.csv"
    args = ["compare", "a", "b", "-m", "revenue", "--from", "2019", "--growth", "--millions"]
    result = CliRunner().invoke(app, [*args, "--decimal", ".", "-o", str(output)])
    assert result.exit_code == 0, result.output
    text = " ".join(result.output.split())
    assert "+151" in text and "+32.0%" in text and "+83.4%" in text
    assert "Change from 2019 to 2025, not adjusted for inflation." in text
    assert "No growth for New" in text
    saved = pd.read_csv(output, index_col="company")
    assert saved.loc["Selver AS", "change"] == pytest.approx(150.826)
    assert saved.loc["Selver AS", "change_pct"] == pytest.approx(0.3201, abs=1e-4)

    monkeypatch.setattr("eurofin.mcp_server.compare", lambda *args, **kwargs: table)
    payload = compare_companies(["a", "b"], start_year=2022, growth=True)
    assert payload["growth"]["OG ELEKTRA"]["change"] == 80_575_149.0
    assert payload["growth"]["New"]["change_pct"] is None  # it starts from a loss
    assert "growth" not in compare_companies(["a", "b"], start_year=2022)
