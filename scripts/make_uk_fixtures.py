"""Regenerate the Companies House fixtures (``tests/fixtures/companies_house``) from a bulk file.

Companies House publishes every day's accounts as iXBRL in a free bulk file
(https://download.companieshouse.gov.uk/en_accountsdata.html). This script keeps, for a few
companies, only what the tests read: the namespace declarations, the contexts and units, and
the tagged figures (``ix:nonFraction``) with the text they display. All free text is dropped,
so no person's name (directors, accountants) is kept.

- Blackbaud Global Limited (06995397): full accounts with an income statement, year to
  31 December 2025;
- Pendle Print Limited (02897158): a balance sheet only, year to 31 March 2026.

Usage:
    uv run python scripts/make_uk_fixtures.py path/to/Accounts_Bulk_Data-2026-12-04.zip
"""

from __future__ import annotations

import re
import sys
import zipfile
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "companies_house"
MEMBERS = {
    "06995397": "Prod223_4365_06995397_20251231.html",
    "02897158": "Prod223_4365_02897158_20260331.html",
    "01074356": "Prod223_4365_01074356_20260331.html",
}
_KEEP = re.compile(
    r"<(?P<tag>[\w-]+:(?:context|unit))\b.*?</(?P=tag)>"
    r"|<(?P<num>[\w-]+:nonFraction)\b[^>]*/>"
    r"|<(?P<num2>[\w-]+:nonFraction)\b[^>]*>.*?</(?P=num2)>",
    re.S | re.I,
)


def minimal(document: str) -> str:
    """The figures of an iXBRL document, without its text."""
    namespaces = dict(re.findall(r'xmlns:([\w-]+)="([^"]+)"', document))
    declarations = " ".join(f'xmlns:{p}="{u}"' for p, u in sorted(namespaces.items()))
    kept = [m.group(0) for m in _KEEP.finditer(document)]
    # Inside a figure, keep only the number it displays.
    kept = [
        re.sub(r"(<[\w-]+:nonFraction\b[^>]*>).*?(</[\w-]+:nonFraction>)", _number, k, flags=re.S | re.I)
        for k in kept
    ]
    body = "\n".join(kept)
    return f'<html {declarations}><body><div style="display:none">\n{body}\n</div></body></html>\n'


def _number(match: re.Match[str]) -> str:
    text = re.sub(r"<[^>]+>", "", match.group(0)[len(match.group(1)) : -len(match.group(2))])
    if not re.fullmatch(r"[\s\d.,()\-–—]*", text):
        raise ValueError(f"unexpected text in a figure: {text!r}")
    return match.group(1) + text.strip() + match.group(2)


def main(bulk: str) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(bulk) as archive:
        for number, member in MEMBERS.items():
            document = archive.read(member).decode("utf-8")
            (OUT / f"{number}.html").write_text(minimal(document), encoding="utf-8")
            print(
                number, len(document) // 1024, "KB ->", (OUT / f"{number}.html").stat().st_size // 1024, "KB"
            )


if __name__ == "__main__":
    main(sys.argv[1])
