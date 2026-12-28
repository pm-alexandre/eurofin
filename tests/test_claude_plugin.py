"""The Claude plugin (plugins/eurofin) is consistent and starts the same eurofin everywhere."""

from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).parent.parent
PLUGIN = ROOT / "plugins" / "eurofin"


def test_plugin_version_is_the_same_everywhere() -> None:
    version = json.loads((PLUGIN / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))["version"]
    project = (PLUGIN / "pyproject.toml").read_text(encoding="utf-8")
    assert f'version = "{version}"' in project
    assert f'"eurofin=={version}"' in project
    lock = (PLUGIN / "uv.lock").read_text(encoding="utf-8")
    locked = re.search(r'name = "eurofin"\nversion = "([^"]+)"', lock)
    assert locked is not None and locked[1] == version


def test_marketplace_points_to_the_plugin() -> None:
    marketplace = json.loads((ROOT / ".claude-plugin" / "marketplace.json").read_text(encoding="utf-8"))
    (entry,) = marketplace["plugins"]
    assert (ROOT / entry["source"]).resolve() == PLUGIN.resolve()


def test_files_stay_under_the_directory_limit() -> None:
    assert all(f.stat().st_size < 256 * 1024 for f in PLUGIN.rglob("*") if f.is_file())
