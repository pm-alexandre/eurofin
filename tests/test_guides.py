"""The guides on the website only use what eurofin exports, and each has a search description."""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

import eurofin

GUIDES = sorted((Path(__file__).parent.parent / "docs" / "guides").glob("*.md"))


def test_there_are_guides() -> None:
    assert GUIDES


@pytest.mark.parametrize("path", GUIDES, ids=lambda p: p.stem)
def test_guide(path: Path) -> None:
    text = path.read_text(encoding="utf-8")
    assert re.match(r"---\ntitle: .+\ndescription: .+\n---\n", text)
    for block in re.findall(r"```python\n(.*?)```", text, re.S):
        for node in ast.walk(ast.parse(block)):
            if isinstance(node, ast.ImportFrom) and node.module == "eurofin":
                assert all(hasattr(eurofin, name.name) for name in node.names)
