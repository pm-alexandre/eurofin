"""On-disk cache for downloaded filings.

Filings on filings.xbrl.org are immutable once published, so a report is cached
forever under its filing id. The cache lives in ``platformdirs.user_cache_dir("eurofin")``
unless the ``EUROFIN_CACHE_DIR`` environment variable points elsewhere.
"""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from typing import Any

from platformdirs import user_cache_dir

logger = logging.getLogger(__name__)


def default_cache_dir() -> Path:
    """Return the cache directory, honouring ``EUROFIN_CACHE_DIR``.

    Example:
        >>> default_cache_dir()  # doctest: +SKIP
        WindowsPath('C:/Users/me/AppData/Local/eurofin/eurofin/Cache')
    """
    override = os.environ.get("EUROFIN_CACHE_DIR")
    return Path(override) if override else Path(user_cache_dir("eurofin"))


class DiskCache:
    """A tiny JSON cache keyed by filing id.

    Args:
        directory: Where to store files. Defaults to :func:`default_cache_dir`.

    Example:
        >>> cache = DiskCache(tmp_path)  # doctest: +SKIP
        >>> cache.set("4393", {"facts": {}})  # doctest: +SKIP
        >>> cache.get("4393")  # doctest: +SKIP
        {'facts': {}}
    """

    def __init__(self, directory: Path | None = None) -> None:
        self.directory = directory or default_cache_dir()

    def _path(self, key: str) -> Path:
        safe = "".join(ch for ch in key if ch.isalnum() or ch in "-_")
        if not safe:
            raise ValueError(f"Invalid cache key: {key!r}")
        return self.directory / "filings" / f"{safe}.json"

    def get(self, key: str) -> dict[str, Any] | None:
        """Return the cached document for ``key``, or ``None`` if absent or unreadable."""
        path = self._path(key)
        if not path.exists():
            return None
        try:
            with path.open(encoding="utf-8") as fh:
                data: dict[str, Any] = json.load(fh)
        except (OSError, json.JSONDecodeError):
            logger.warning("Ignoring corrupt cache file %s", path)
            return None
        logger.debug("Cache hit for filing %s", key)
        return data

    def set(self, key: str, value: dict[str, Any]) -> None:
        """Store ``value`` under ``key`` (written atomically)."""
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        with tmp.open("w", encoding="utf-8") as fh:
            json.dump(value, fh)
        tmp.replace(path)
