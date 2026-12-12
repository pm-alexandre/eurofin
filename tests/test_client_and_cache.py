from __future__ import annotations

from pathlib import Path

import httpx
import pytest

from eurofin.cache import DiskCache
from eurofin.sources import xbrl_filings
from eurofin.sources.xbrl_filings import USER_AGENT, XbrlFilingsClient


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(xbrl_filings.time, "sleep", lambda _s: None)


def make_client(tmp_path: Path, handler: httpx.MockTransport) -> XbrlFilingsClient:
    http = httpx.Client(base_url=xbrl_filings.BASE_URL, transport=handler, headers={"User-Agent": USER_AGENT})
    return XbrlFilingsClient(cache=DiskCache(tmp_path), http=http)


def test_cache_roundtrip_and_key_sanitising(tmp_path: Path) -> None:
    cache = DiskCache(tmp_path)
    assert cache.get("42") is None
    cache.set("42", {"facts": {}})
    assert cache.get("42") == {"facts": {}}
    assert (tmp_path / "filings" / "42.json").exists()
    with pytest.raises(ValueError):
        cache.set("../..", {})


def test_corrupt_cache_file_is_ignored(tmp_path: Path) -> None:
    (tmp_path / "filings").mkdir()
    (tmp_path / "filings" / "7.json").write_text("{not json", encoding="utf-8")
    assert DiskCache(tmp_path).get("7") is None


def test_report_is_downloaded_once_then_cached(tmp_path: Path) -> None:
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(200, json={"documentInfo": {}, "facts": {"f": 1}})

    client = make_client(tmp_path, httpx.MockTransport(handler))
    assert client.load_report("9", "/x.json")["facts"] == {"f": 1}
    assert client.load_report("9", "/x.json")["facts"] == {"f": 1}
    assert len(calls) == 1
    assert calls[0].headers["User-Agent"].startswith("eurofin/")


def test_retries_transient_errors(tmp_path: Path) -> None:
    responses = iter([httpx.ReadTimeout("slow"), httpx.Response(503), httpx.Response(200, json={"data": []})])

    def handler(request: httpx.Request) -> httpx.Response:
        item = next(responses)
        if isinstance(item, Exception):
            raise item
        return item

    client = make_client(tmp_path, httpx.MockTransport(handler))
    assert client.list_filings("X") == []


def test_rate_limit_honours_retry_after(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    waits: list[float] = []
    monkeypatch.setattr(xbrl_filings.time, "sleep", waits.append)
    responses = iter(
        [httpx.Response(429, headers={"Retry-After": "7"}), httpx.Response(200, json={"data": []})]
    )
    client = make_client(tmp_path, httpx.MockTransport(lambda r: next(responses)))
    assert client.list_filings("X") == []
    assert 7.0 in waits


def test_rate_limit_without_retry_after_backs_off_harder() -> None:
    assert xbrl_filings._retry_delay(0, httpx.Response(429)) == 5.0
    assert xbrl_filings._retry_delay(0, httpx.Response(503)) == 1.0
    assert xbrl_filings._retry_delay(10, httpx.Response(429)) == xbrl_filings._MAX_WAIT


def test_gives_up_after_max_retries(tmp_path: Path) -> None:
    client = make_client(tmp_path, httpx.MockTransport(lambda r: httpx.Response(503)))
    with pytest.raises(httpx.HTTPStatusError):
        client.list_filings("X")


def test_client_errors_are_not_retried(tmp_path: Path) -> None:
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return httpx.Response(404)

    with pytest.raises(httpx.HTTPStatusError):
        make_client(tmp_path, httpx.MockTransport(handler)).list_filings("X")
    assert len(calls) == 1
