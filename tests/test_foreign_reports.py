"""Reports of another company listed under a LEI (real case: PREFAB SA's 2021 report under Romgaz)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from eurofin import Company
from eurofin.cache import DiskCache
from eurofin.company import same_company
from eurofin.sources.xbrl_filings import XbrlFilingsClient

ROMGAZ = "2549009R7KJ38D9RW354"
REGISTERED = 'SOCIETATEA NATIONALA DE GAZE NATURALE "ROMGAZ" SA'


class OfflineClient(XbrlFilingsClient):
    """Filing list as filings.xbrl.org gives it for Romgaz's 2021 year: both versions added the same day."""

    def __init__(self, cache_dir: Path, ids: list[str]) -> None:
        super().__init__(cache=DiskCache(cache_dir))
        self.ids = ids

    def get_entity(self, lei: str) -> dict[str, str] | None:
        return {"lei": lei, "name": REGISTERED}

    def list_filings(self, lei: str) -> list[dict[str, Any]]:
        added = "2022-07-13 00:00:00"
        return [
            {"id": i, "period_end": "2021-12-31", "date_added": added, "json_url": f"/{i}.json"}
            for i in self.ids
        ]

    def load_report(self, filing_id: str, json_url: str) -> dict[str, Any]:
        cached = self.cache.get(filing_id)
        assert cached is not None
        return cached


def test_names_of_the_same_company() -> None:
    assert same_company(REGISTERED, " S.N.G.N. Romgaz S.A.")
    assert not same_company(REGISTERED, "PREFAB SA")
    assert same_company("Renault", "Renault Group")
    assert same_company("LVMH MOET HENNESSY LOUIS VUITTON", "LVMH")
    assert same_company("ASML Holding N.V.", "ASML Holding NV")
    assert same_company("AS Tallink Grupp", "Tallink Grupp AS")
    assert same_company("Air Liquide S.A", "")  # no name in the report: nothing to say


def test_the_company_s_own_version_is_used(cache_dir: Path) -> None:
    # PREFAB's report (2701) comes first in the list: it used to be the one shown for Romgaz.
    romgaz = Company(ROMGAZ, client=OfflineClient(cache_dir, ["2701", "2702"]))
    fin = romgaz.financials(years=1)
    assert [f.id for f in fin.filings] == ["2702"]
    # Romgaz's 2021 annual report (thousand lei): equity 8,981,153; net profit 1,914,987.
    assert fin.balance_sheet().to_df().loc["total_equity", 2021] == 8_981_153_000
    assert fin.income_statement().to_df().loc["net_income", 2021] == 1_914_987_000
    assert fin.check() == []


def test_another_company_s_report_alone_is_left_out(cache_dir: Path, caplog: Any) -> None:
    romgaz = Company(ROMGAZ, client=OfflineClient(cache_dir, ["2701"]))
    assert romgaz.annual_filings() == []
    assert "PREFAB SA" in caplog.text
