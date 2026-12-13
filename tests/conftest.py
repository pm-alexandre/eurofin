from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

import pytest

from eurofin.cache import DiskCache
from eurofin.filing import Filing
from eurofin.sources.xbrl_filings import XbrlFilingsClient

FIXTURES = Path(__file__).parent / "fixtures" / "filings"

VINCI_LEI = "213800WFQ334R8UXUG83"
# Real Vinci filings on filings.xbrl.org, trimmed to mapped concepts (see scripts/make_fixtures.py).
VINCI_FILINGS = {"23793": "2025-12-31", "17110": "2024-12-31", "12530": "2023-12-31"}
BOUYGUES = ("969500MOCLNQFNZN0D63", "17703", "2024-12-31")
EIFFAGE = ("969500OQXKE5WDM9M994", "13309", "2023-12-31")


@pytest.fixture(autouse=True)
def _isolated_cache(tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch) -> None:
    """Never read or write the user's real cache: every test starts from an empty one."""
    monkeypatch.setenv("EUROFIN_CACHE_DIR", str(tmp_path_factory.mktemp("cache")))


@pytest.fixture
def cache_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A cache pre-filled with the trimmed real filings, used by default by every client."""
    shutil.copytree(FIXTURES, tmp_path / "filings")
    monkeypatch.setenv("EUROFIN_CACHE_DIR", str(tmp_path))
    return tmp_path


@pytest.fixture
def client(cache_dir: Path) -> XbrlFilingsClient:
    return XbrlFilingsClient(cache=DiskCache(cache_dir))


def make_filing(client: XbrlFilingsClient, lei: str, filing_id: str, period_end: str) -> Filing:
    attrs: dict[str, Any] = {"id": filing_id, "period_end": period_end, "json_url": "/offline.json"}
    return Filing.from_api(lei, attrs, client)


@pytest.fixture
def vinci_filings(client: XbrlFilingsClient) -> list[Filing]:
    return [make_filing(client, VINCI_LEI, fid, end) for fid, end in VINCI_FILINGS.items()]


@pytest.fixture(scope="module")
def vcr_config() -> dict[str, Any]:
    return {
        "filter_headers": ["authorization", "cookie", "set-cookie"],
        "decode_compressed_response": True,
    }
