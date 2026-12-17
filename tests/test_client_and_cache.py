from __future__ import annotations

import gzip
import json
import os
import threading
import time
from pathlib import Path

import httpx
import pytest

from eurofin.cache import DiskCache
from eurofin.sources import xbrl_filings
from eurofin.sources.xbrl_filings import USER_AGENT, XbrlFilingsClient

_REAL_SLEEP = time.sleep  # the no_sleep fixture patches time.sleep for the whole process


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
    assert (tmp_path / "filings" / "42.json.gz").exists()  # stored compressed
    assert json.loads(gzip.decompress((tmp_path / "filings" / "42.json.gz").read_bytes())) == {"facts": {}}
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


def test_plain_json_from_older_versions_is_read_then_compressed(tmp_path: Path) -> None:
    legacy = tmp_path / "filings" / "8.json"
    legacy.parent.mkdir()
    legacy.write_text('{"facts": {"f": 1}}', encoding="utf-8")
    os.utime(legacy, (1_700_000_000, 1_700_000_000))
    cache = DiskCache(tmp_path)
    assert cache.has("8")
    assert cache.get("8") == {"facts": {"f": 1}}
    assert not legacy.exists()
    compressed = tmp_path / "filings" / "8.json.gz"
    assert compressed.stat().st_mtime == 1_700_000_000  # keeps its age
    assert cache.get("8") == {"facts": {"f": 1}}


def test_max_age(tmp_path: Path) -> None:
    cache = DiskCache(tmp_path)
    cache.set("k", {"a": 1})
    assert cache.get("k", max_age=60) == {"a": 1}
    old = time.time() - 120
    os.utime(tmp_path / "filings" / "k.json.gz", (old, old))
    assert cache.get("k", max_age=60) is None
    assert cache.get("k") == {"a": 1}  # reports never expire


def test_company_metadata_is_cached_for_a_while(tmp_path: Path) -> None:
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        attrs = {"identifier": "L", "name": "ACME"}
        if request.url.path == "/api/filings":
            return httpx.Response(
                200, json={"data": [{"id": "1", "attributes": {"period_end": "2025-12-31"}}]}
            )
        return httpx.Response(200, json={"data": [{"attributes": attrs}]})

    client = make_client(tmp_path, httpx.MockTransport(handler))
    for _ in range(2):
        assert client.list_filings("L") == [{"id": "1", "period_end": "2025-12-31"}]
        assert client.get_entity("L") == {"lei": "L", "name": "ACME"}
        assert client.search_entities("acme") == [{"lei": "L", "name": "ACME"}]
    assert calls == ["/api/filings", "/api/entities", "/api/entities"]  # second round: no call

    old = time.time() - xbrl_filings.METADATA_MAX_AGE - 1
    for path in (tmp_path / "filings").glob("xf-filings-*"):
        os.utime(path, (old, old))
    client.list_filings("L")  # expired: asked again, so a newly filed report shows up
    assert calls[-1] == "/api/filings"


def test_prefetch_downloads_side_by_side_and_once(tmp_path: Path) -> None:
    active, peak, calls = 0, 0, []
    lock = threading.Lock()

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal active, peak
        with lock:
            active += 1
            peak = max(peak, active)
            calls.append(request.url.path)
        _REAL_SLEEP(0.05)
        with lock:
            active -= 1
        return httpx.Response(200, json={"documentInfo": {}, "facts": {}})

    client = make_client(tmp_path, httpx.MockTransport(handler))
    client.cache.set("0", {"facts": {}})  # already cached: not downloaded
    reports = [(str(i), f"/{i}.json") for i in range(7)]
    client.prefetch([*reports, reports[1]])
    assert sorted(calls) == [f"/{i}.json" for i in range(1, 7)]  # each missing report once
    assert 1 < peak <= xbrl_filings._PARALLEL_DOWNLOADS
    assert all(client.cache.has(i) for i, _ in reports)


def test_calls_stay_spaced_across_threads(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    client = make_client(tmp_path, httpx.MockTransport(lambda r: httpx.Response(200, json={"data": []})))
    slots: list[float] = []
    monkeypatch.setattr(xbrl_filings.time, "sleep", _REAL_SLEEP)
    monkeypatch.setattr(xbrl_filings, "_MIN_INTERVAL", 0.05)
    original = client._wait_for_slot

    def record() -> None:
        original()
        slots.append(time.monotonic())

    monkeypatch.setattr(client, "_wait_for_slot", record)
    threads = [threading.Thread(target=client.list_filings, args=(f"L{i}",)) for i in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    slots.sort()
    assert all(b - a >= 0.04 for a, b in zip(slots, slots[1:], strict=False))
