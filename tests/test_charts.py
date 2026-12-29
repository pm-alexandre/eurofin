"""Charts: what is drawn, what is written on them, and what is refused."""

from __future__ import annotations

import math
import sys
from pathlib import Path

import pandas as pd
import pytest
from typer.testing import CliRunner

from eurofin import chart
from eurofin.charts import _Numbers, _spread, currency_of
from eurofin.cli import app

# The recording of another test: an absolute path, as Linux refuses "../" through a missing folder.
VINCI = str(Path(__file__).parent / "cassettes" / "test_cli" / "test_compare_copy_with_year_range.yaml")


def compared(rows: dict[str, dict[int, float]], metric: str = "revenue", **attrs: object) -> pd.DataFrame:
    table = pd.DataFrame(rows).T
    table.attrs.update(
        metric=metric,
        accounts=dict.fromkeys(rows, "consolidated"),
        currencies=dict.fromkeys(rows, ["EUR"]),
    )
    table.attrs.update(attrs)
    return table


def texts(figure: object) -> str:
    axes = figure.axes[0]  # type: ignore[attr-defined]
    return "\n".join(t.get_text() for t in [*figure.texts, *axes.texts])  # type: ignore[attr-defined]


def test_several_companies_give_named_lines_with_gaps() -> None:
    table = compared({"A": {2022: 1e9, 2023: math.nan, 2024: 3e9}, "B": {2022: 2e9, 2023: 2e9, 2024: 2e9}})
    figure = chart(table)
    first = figure.axes[0].lines[0]
    assert first.get_xdata().tolist() == [2022, 2023, 2024]
    assert math.isnan(first.get_ydata()[1])  # the missing year is a gap, not a zero
    written = texts(figure)
    assert "A\n€3,000m" in written and "B\n€2,000m" in written
    assert "Sales, not profit." in written and "Group accounts." in written
    assert figure.axes[0].get_ylim()[0] == 0


def test_a_year_nobody_reported_keeps_its_place() -> None:
    figure = chart(compared({"A": {2021: 1e6, 2023: 2e6}, "B": {2021: 1e6, 2023: 2e6}}))
    assert figure.axes[0].lines[0].get_xdata().tolist() == [2021, 2022, 2023]


def test_one_year_gives_a_ranking() -> None:
    figure = chart(
        compared({"Small": {2024: 1e6}, "Big": {2024: 5e6}, "None": {2024: math.nan}}, "net_income")
    )
    names = [t.get_text() for t in figure.axes[0].get_yticklabels()]
    assert names == ["Big", "Small"]  # a company without a figure is left out
    assert "Sales, not profit." not in texts(figure)


def test_own_accounts_and_mixed_accounts_are_said() -> None:
    rows = {"A": {2023: 1e6, 2024: 1e6}, "B": {2023: 1e6, 2024: 1e6}}
    own = chart(compared(rows, accounts={"A": "statutory", "B": "statutory"}))
    assert "Accounts of each company itself, not its group." in texts(own)
    mixed = chart(compared(rows, accounts={"A": "statutory", "B": "consolidated"}))
    assert "Not like for like: A" in texts(mixed)


def test_ratios_need_no_common_currency() -> None:
    rows = {"A": {2023: 0.05, 2024: 0.0712}, "B": {2023: 0.01, 2024: -0.02}}
    figure = chart(compared(rows, "net_margin", currencies={"A": ["EUR"], "B": ["RON"]}))
    assert "7.1%" in texts(figure) and "-2.0%" in texts(figure)


def test_refusals() -> None:
    with pytest.raises(ValueError, match="different currencies"):
        chart(compared({"A": {2024: 1.0}, "B": {2024: 1.0}}, currencies={"A": ["EUR"], "B": ["RON"]}))
    with pytest.raises(ValueError, match="Nothing to draw"):
        chart(compared({"A": {2024: math.nan}}))
    with pytest.raises(ValueError, match="too many"):
        chart(compared({str(i): {2024: 1.0} for i in range(9)}))
    with pytest.raises(ValueError, match="returned by compare"):
        chart(pd.DataFrame({"value": [1.0]}))
    with pytest.raises(ValueError, match=r"\.gif"):
        chart(compared({"A": {2024: 1.0}}), "x.gif")


def test_without_matplotlib_the_error_says_what_to_install(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(sys.modules, "matplotlib.figure", None)
    with pytest.raises(ImportError, match=r"eurofin\[charts\]"):
        chart(compared({"A": {2024: 1.0}}))


def test_amounts_are_written_with_one_scale() -> None:
    number = _Numbers(75.4e9, "amount", "EUR")
    assert (number(75.372e9), number(-1e9), number.tick(2e10), number.tick(0.0)) == (
        "€75.4bn",
        "-€1.0bn",
        "€20bn",
        "0",
    )
    assert _Numbers(5e6, "amount", "NOK")(4.25e6) == "NOK 4.2m"
    assert _Numbers(9.0, "per_share", "EUR")(8.534) == "€8.53"


def test_labels_are_kept_apart_in_order() -> None:
    placed = _spread([5.0, 5.1, 5.2, 50.0], 4.0)
    assert placed == sorted(placed) and placed[3] == 50.0
    assert min(b - a for a, b in zip(placed, placed[1:], strict=False)) == pytest.approx(4.0)


def test_currencies_come_from_units() -> None:
    assert currency_of(["iso4217:EUR", None, math.nan, "iso4217:USD/xbrli:shares", "xbrli:pure"]) == [
        "EUR",
        "USD",
    ]


@pytest.mark.vcr(VINCI)
def test_compare_command_saves_a_chart(cache_dir: Path, tmp_path: Path) -> None:
    image = tmp_path / "vinci.png"
    args = ["compare", "vinci", "-m", "revenue", "--from", "2024", "-o", str(image), "--title", "Vinci"]
    result = CliRunner().invoke(app, args)
    assert result.exit_code == 0, result.output
    assert image.read_bytes().startswith(b"\x89PNG")


@pytest.mark.vcr(VINCI)
def test_real_comparison_carries_what_a_chart_needs(cache_dir: Path) -> None:
    from eurofin import compare

    table = compare(["vinci"], "revenue", start=2024)
    assert table.attrs["metric"] == "revenue" and table.attrs["currencies"] == {"VINCI": ["EUR"]}
    assert "€75.4bn" in texts(chart(table))
