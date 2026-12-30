"""The figures of the website's "Look up a company" page (scripts/make_lookup_data.py)."""

from __future__ import annotations

import importlib.util
import math
from datetime import date
from pathlib import Path
from types import ModuleType

import pandas as pd
import pytest

SCRIPT = Path(__file__).parent.parent / "scripts" / "make_lookup_data.py"


@pytest.fixture(scope="module")
def script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("make_lookup_data", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _year(year: int, rows: dict[str, tuple[float, float, str]]) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "id": list(rows),
            "period_end": date(year, 12, 31),
            "currency": [currency for *_, currency in rows.values()],
            "v:revenue": [revenue for revenue, *_ in rows.values()],
            "v:net_income": [income for _, income, _ in rows.values()],
            "v:total_assets": math.nan,
            "v:total_equity": 0.0,
        }
    )


def test_lookup_file(script: ModuleType) -> None:
    tables = {
        2022: _year(2022, {"EE:1": (9e6, 1e6, "EUR"), "EE:4": (8e6, 1.0, "EUR")}),
        2023: _year(2023, {"EE:2": (3_000_400, -1_600, "EUR"), "EE:3": (5e6, 1.0, "LVL")}),
        2024: _year(2024, {"EE:1": (math.nan, 2e6, "EUR"), "EE:2": (1e6, 0.0, "EUR")}),
        2025: _year(2025, {"EE:1": (4e6, 3e6, "EUR"), "EE:5": (1_999_999, 1.0, "EUR")}),
    }
    years = list(tables)
    companies = script.collect(tables.__getitem__, years)
    # EE:3 is not in euros, EE:4 was large too long ago, EE:5 is too small.
    assert set(companies) == {"EE:1", "EE:2"}

    data = script.pack(companies, {"EE:1": "One", "EE:2": "Two"}, years, date(2026, 12, 30))
    assert data["metrics"] == ["revenue", "net_income", "total_assets", "total_equity"]
    missing = [None] * 4
    assert data["companies"] == [
        [
            "EE:1",
            "One",
            "2025-12-31",
            [9000, None, None, 4000],
            [1000, None, 2000, 3000],
            missing,
            [0, None, 0, 0],
        ],
        [
            "EE:2",
            "Two",
            "2024-12-31",
            [None, 3000, 1000, None],
            [None, -2, 0, None],
            missing,
            [None, 0, 0, None],
        ],
    ]
