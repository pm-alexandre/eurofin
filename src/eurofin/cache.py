"""On-disk cache for downloaded filings and registry answers.

Filings on filings.xbrl.org are immutable once published, so a report is cached forever under
its filing id. Answers that can change (the list of a company's reports, a name search) are
cached with a maximum age instead. The cache lives in ``platformdirs.user_cache_dir("eurofin")``
unless the ``EUROFIN_CACHE_DIR`` environment variable points elsewhere.

Documents are stored as gzip-compressed JSON (``.json.gz``): xBRL-JSON reports shrink about
tenfold and read just as fast. Plain ``.json`` files written by eurofin 0.6 and earlier are still
read, and compressed the first time they are.
"""

from __future__ import annotations

import gzip
import io
import json
import logging
import os
import time
from pathlib import Path
from typing import Any

from platformdirs import user_cache_dir

logger = logging.getLogger(__name__)

_COMPRESSION_LEVEL = 6  # gzip's default: ~10x smaller reports, ~0.1 s to write 7 MB


def default_cache_dir() -> Path:
    """Return the cache directory, honouring ``EUROFIN_CACHE_DIR``.

    Example:
        >>> default_cache_dir()  # doctest: +SKIP
        WindowsPath('C:/Users/me/AppData/Local/eurofin/eurofin/Cache')
    """
    override = os.environ.get("EUROFIN_CACHE_DIR")
    return Path(override) if override else Path(user_cache_dir("eurofin"))


class DiskCache:
    """A tiny compressed JSON cache keyed by filing id (or any short key).

    Args:
        directory: Where to store files. Defaults to :func:`default_cache_dir`.

    Example:
        >>> cache = DiskCache(tmp_path)  # doctest: +SKIP
        >>> cache.set("4393", {"facts": {}})  # doctest: +SKIP
        >>> cache.get("4393")  # doctest: +SKIP
        {'facts': {}}
        >>> cache.get("xf-filings-213800WFQ334R8UXUG83", max_age=12 * 3600)  # doctest: +SKIP
    """

    def __init__(self, directory: Path | None = None) -> None:
        self.directory = directory or default_cache_dir()

    def _path(self, key: str) -> Path:
        if not any(ch.isalnum() for ch in key):
            raise ValueError(f"Invalid cache key: {key!r}")
        # Percent-encode anything that is not filename-safe instead of dropping it:
        # dropping it made distinct keys collide ("air liquide" vs "airliquide",
        # "l'oreal" vs "loreal"), so one search could be served another's answer.
        # "%" itself is encoded, so a literal "%20" cannot mimic an encoded space.
        safe = "".join(
            ch if ch.isalnum() or ch in "-_" else "".join(f"%{byte:02X}" for byte in ch.encode())
            for ch in key
        )
        return self.directory / "filings" / f"{safe}.json.gz"

    def get(self, key: str, *, max_age: float | None = None) -> dict[str, Any] | None:
        """Return the cached document for ``key``, or ``None`` if absent, unreadable or too old.

        Args:
            key: Cache key (a filing id, or a key such as ``"filings-<LEI>"``).
            max_age: Maximum age in seconds; older entries count as absent. ``None``: no limit.
        """
        path = self._path(key)
        legacy = path.with_suffix("")  # "<key>.json", written by eurofin 0.6 and earlier
        source = path if path.exists() else legacy if legacy.exists() else None
        if source is None:
            return None
        if max_age is not None and time.time() - source.stat().st_mtime > max_age:
            logger.debug("Cache entry %s is older than %.0f s", key, max_age)
            return None
        try:
            if source is path:
                with gzip.open(path, "rt", encoding="utf-8") as fh:
                    data: dict[str, Any] = json.load(fh)
            else:
                with legacy.open(encoding="utf-8") as fh:
                    data = json.load(fh)
        except (OSError, EOFError, json.JSONDecodeError):
            logger.warning("Ignoring corrupt cache file %s", source)
            return None
        if source is legacy:
            self._compress_legacy(key, data, legacy)
        logger.debug("Cache hit for %s", key)
        return data

    def saved_at(self, key: str) -> float | None:
        """When ``key`` was saved (seconds since the epoch), or ``None`` if it is not cached."""
        path = self._path(key)
        for source in (path, path.with_suffix("")):
            if source.exists():
                return source.stat().st_mtime
        return None

    def has(self, key: str) -> bool:
        """Whether ``key`` is cached, without reading it (age not checked)."""
        path = self._path(key)
        return path.exists() or path.with_suffix("").exists()

    def set(self, key: str, value: dict[str, Any]) -> None:
        """Store ``value`` under ``key`` (compressed, written atomically)."""
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f"{path.name}.{os.getpid()}.{id(value)}.tmp")
        with (
            tmp.open("wb") as raw,
            gzip.GzipFile(
                filename="", mode="wb", fileobj=raw, compresslevel=_COMPRESSION_LEVEL, mtime=0
            ) as gz,
            io.TextIOWrapper(gz, encoding="utf-8") as fh,
        ):
            json.dump(value, fh)
        tmp.replace(path)

    def _compress_legacy(self, key: str, data: dict[str, Any], legacy: Path) -> None:
        """Rewrite a plain ``.json`` entry compressed, keeping its date, then remove the original."""
        try:
            mtime = legacy.stat().st_mtime
            self.set(key, data)
            os.utime(self._path(key), (mtime, mtime))
            legacy.unlink()
        except OSError as exc:  # read-only cache, file in use...: keep the plain file
            logger.debug("Could not compress cache file %s: %s", legacy, exc)
