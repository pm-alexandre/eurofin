"""server.json (the official MCP registry entry) matches the package it describes."""

from __future__ import annotations

import json
from pathlib import Path

from eurofin import __version__

ROOT = Path(__file__).parent.parent


def test_registry_entry_matches_the_package() -> None:
    server = json.loads((ROOT / "server.json").read_text(encoding="utf-8"))
    assert server["version"] == __version__
    assert [p["version"] for p in server["packages"]] == [__version__]
    assert len(server["description"]) <= 100  # the registry refuses longer ones
    # The registry looks for this line in the README shown on PyPI
    assert f"mcp-name: {server['name']} -->" in (ROOT / "README.md").read_text(encoding="utf-8")
