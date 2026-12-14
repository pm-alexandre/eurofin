"""EPS against net income / weighted average shares (trimmed real reports)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from eurofin import Company
from eurofin.cache import DiskCache
from eurofin.checks import check_per_share
from eurofin.sources.xbrl_filings import XbrlFilingsClient

RENAULT = "969500F7JLTX36OUI695"
HEINEKEN = "724500K5PTPSST86UQ23"
REPORTS = {RENAULT: ("2925", "2021-12-31", "Renault"), HEINEKEN: ("17066", "2024-12-31", "Heineken N.V.")}


class OfflineClient(XbrlFilingsClient):
    def __init__(self, cache_dir: Path) -> None:
        super().__init__(cache=DiskCache(cache_dir))

    def get_entity(self, lei: str) -> dict[str, str] | None:
        return {"lei": lei, "name": REPORTS[lei][2]}

    def list_filings(self, lei: str) -> list[dict[str, Any]]:
        report, end, _ = REPORTS[lei]
        return [{"id": report, "period_end": end, "json_url": f"/{report}.json"}]

    def load_report(self, filing_id: str, json_url: str) -> dict[str, Any]:
        cached = self.cache.get(filing_id)
        assert cached is not None
        return cached


def test_mis_scaled_eps_is_reported(cache_dir: Path) -> None:
    # Renault Group's 2021 report tags a basic EPS of 326 (decimals 2) for 3.26 euros: net income
    # attributable to owners 888 million euros, 272,102 thousand shares tagged as 272,102.
    fin = Company(RENAULT, client=OfflineClient(cache_dir)).financials(years=1)
    issues = [i for i in fin.check() if i.check == "per share"]
    assert len(issues) == 1
    assert issues[0].fiscal_year == 2021
    assert "basic EPS 326" in issues[0].message
    assert "888,000,000 / 272,102" in issues[0].message


def test_consistent_eps_raises_nothing(cache_dir: Path) -> None:
    # Heineken 2024: 1.75 euros against 978 million / 560,188,961 shares (1.746).
    fin = Company(HEINEKEN, client=OfflineClient(cache_dir)).financials(years=1)
    assert check_per_share(fin.filings) == []
    assert fin.income_statement().to_df().loc["eps_basic", 2024] == 1.75
