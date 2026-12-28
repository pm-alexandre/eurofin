"""Selection of annual reports among interim ones, and fiscal-year labels (real trimmed filings)."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

import pytest

from eurofin import Company
from eurofin.cache import DiskCache
from eurofin.filing import Filing
from eurofin.sources.xbrl_filings import XbrlFilingsClient

NOVO = "549300DAQ1CVT6CXN342"
AHOLD = "724500C9GNBV20UYRX36"

# Filing lists as returned by filings.xbrl.org (id, period_end), newest first.
FILINGS = {
    NOVO: [
        ("27965", "2026-09-30"),  # Q3 interim
        ("25919", "2026-06-30"),  # half-year interim
        ("24884", "2026-03-31"),  # Q1 interim
        ("24266", "2025-12-31"),  # annual
        ("21240", "2025-09-30"),  # interim: must be skipped without being downloaded
        ("17554", "2024-12-31"),  # annual
    ],
}


class OfflineClient(XbrlFilingsClient):
    """Real report parsing from the fixtures cache, canned filing lists, no network."""

    def __init__(self, cache_dir: Path, ahold: list[tuple[str, str]]) -> None:
        super().__init__(cache=DiskCache(cache_dir))
        self.lists = {**FILINGS, AHOLD: ahold}
        self.downloaded: list[str] = []
        self.prefetched: list[list[str]] = []

    def outdated_since(self, lei: str) -> None:
        return None

    def prefetch(self, reports: Any) -> None:
        self.prefetched.append([filing_id for filing_id, _url in reports])

    def get_entity(self, lei: str) -> dict[str, str] | None:
        return {"lei": lei, "name": "NOVO NORDISK A/S" if lei == NOVO else "Ahold Delhaize"}

    def list_filings(self, lei: str) -> list[dict[str, Any]]:
        return [{"id": i, "period_end": end, "json_url": f"/{i}.json"} for i, end in self.lists[lei]]

    def load_report(self, filing_id: str, json_url: str) -> dict[str, Any]:
        self.downloaded.append(filing_id)
        cached = self.cache.get(filing_id)
        assert cached is not None, f"filing {filing_id} should not be downloaded"
        return cached


def test_interim_reports_are_skipped(cache_dir: Path) -> None:
    client = OfflineClient(cache_dir, ahold=[])
    novo = Company(NOVO, client=client)
    annual = novo.annual_filings(2)
    assert [(f.id, f.period_end) for f in annual] == [
        ("24266", date(2025, 12, 31)),
        ("17554", date(2024, 12, 31)),
    ]
    # The three 2026 interims were opened to check them; the 2025 Q3 one was skipped by date.
    assert "21240" not in client.downloaded


def test_interim_reports_never_reach_statements(cache_dir: Path) -> None:
    novo = Company(NOVO, client=OfflineClient(cache_dir, ahold=[]))
    income = novo.financials(years=2).income_statement()
    assert income.to_df().columns.tolist() == [2024, 2025]
    assert income.currencies == ["DKK"]
    assert set(income.details["filing_id"]) == {"24266", "17554"}


AHOLD_FILINGS = [
    ("23719", "2025-12-28"),
    ("17058", "2024-12-29"),
    ("12476", "2023-12-31"),
    ("4415", "2023-01-01"),  # 52-week year 2022, closing on 1 January 2023
    ("2778", "2022-01-02"),  # 52-week year 2021
]


def test_52_53_week_years_get_distinct_labels(cache_dir: Path) -> None:
    ahold = Company(AHOLD, client=OfflineClient(cache_dir, ahold=AHOLD_FILINGS))
    annual = ahold.annual_filings(5)
    assert [f.fiscal_year for f in annual] == [2025, 2024, 2023, 2022, 2021]
    balance = ahold.financials(years=5).balance_sheet().to_df()
    assert balance.columns.tolist() == [2021, 2022, 2023, 2024, 2025]
    assert balance.columns.is_unique


def test_fiscal_year_labels() -> None:
    def label(day: date) -> int:
        return Filing(id="1", lei="X", period_end=day, json_url="/x").fiscal_year

    assert label(date(2024, 12, 31)) == 2024
    assert label(date(2023, 1, 1)) == 2022  # 52/53-week year drifting into January (Ahold)
    assert label(date(2025, 1, 31)) == 2024  # retail year ending in January (Inditex)
    assert label(date(2025, 6, 30)) == 2025
    assert label(date(2025, 3, 31)) == 2025


class PublicationDateClient(OfflineClient):
    """Unilever-like case: the API dates each report on its publication day, not its closing date."""

    def get_entity(self, lei: str) -> dict[str, str] | None:
        return {"lei": lei, "name": "UNILEVER PLC"}

    def list_filings(self, lei: str) -> list[dict[str, Any]]:
        return [
            {"id": "u25", "period_end": "2026-02-12", "json_url": "/u25.json"},
            {"id": "u24", "period_end": "2025-02-13", "json_url": "/u24.json"},
        ]

    def load_report(self, filing_id: str, json_url: str) -> dict[str, Any]:
        year = 2000 + int(filing_id[1:])
        period = f"{year}-01-01T00:00:00/{year + 1}-01-01T00:00:00"
        dims = {"concept": "ifrs-full:Revenue", "period": period, "unit": "iso4217:EUR"}
        return {"facts": {"f1": {"value": str(year * 1000), "decimals": 0, "dimensions": dims}}}


def test_publication_date_is_replaced_by_closing_date(cache_dir: Path) -> None:
    unilever = Company("549300MKFYEKVRWML317", client=PublicationDateClient(cache_dir, ahold=[]))
    annual = unilever.annual_filings(2)
    assert [(f.id, f.period_end, f.fiscal_year) for f in annual] == [
        ("u25", date(2025, 12, 31), 2025),
        ("u24", date(2024, 12, 31), 2024),
    ]
    revenue = unilever.financials(years=2).income_statement().to_df().loc["revenue"]
    assert revenue.to_dict() == {2024: 2_024_000, 2025: 2_025_000}


def test_year_range(cache_dir: Path) -> None:
    novo = Company(NOVO, client=OfflineClient(cache_dir, ahold=[]))
    assert [f.fiscal_year for f in novo.annual_filings(start=2025, end=2025)] == [2025]
    assert [f.fiscal_year for f in novo.annual_filings(start=2024)] == [2025, 2024]


def test_years_asked_for_but_not_published_are_reported(cache_dir: Path) -> None:
    # ESEF reports start in fiscal 2020/2021, and this fixture list stops at 2024.
    fin = Company(NOVO, client=OfflineClient(cache_dir, ahold=[])).financials(start=2022, end=2025)
    assert fin.income_statement().to_df().columns.tolist() == [2024, 2025]
    issues = [str(i) for i in fin.check() if i.check == "missing years"]
    assert issues == ["no annual report available for 2022, 2023"]


def test_invalid_year_range(cache_dir: Path) -> None:
    novo = Company(NOVO, client=OfflineClient(cache_dir, ahold=[]))
    with pytest.raises(ValueError, match="after end"):
        novo.financials(start=2025, end=2021)


def test_likely_reports_are_fetched_side_by_side(cache_dir: Path) -> None:
    client = OfflineClient(cache_dir, ahold=AHOLD_FILINGS)
    Company(AHOLD, client=client).annual_filings(3)
    assert client.prefetched == [["23719", "17058", "12476"]]  # 2 Jan and 31 Dec are 2 days apart

    client = OfflineClient(cache_dir, ahold=AHOLD_FILINGS)
    Company(AHOLD, client=client).annual_filings(start=2022, end=2023)
    assert client.prefetched == [["12476", "4415"]]


def test_companies_with_interim_reports_are_not_prefetched(cache_dir: Path) -> None:
    # Novo Nordisk files quarterly: prefetching would download interim reports for nothing.
    client = OfflineClient(cache_dir, ahold=[])
    Company(NOVO, client=client).annual_filings(2)
    assert client.prefetched == []
    assert "21240" not in client.downloaded
