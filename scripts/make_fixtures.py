"""Regenerate the small test fixtures from real filings.

Keeps only the facts of concepts mapped in ``eurofin.concepts`` (dimensional ones included, to
test filtering), so fixtures stay small and the repo never contains full downloaded filings.

Usage:
    uv run python scripts/make_fixtures.py
"""

from __future__ import annotations

import json
from pathlib import Path

from eurofin import Company
from eurofin.concepts import LINE_ITEMS
from eurofin.sources.xbrl_filings import XbrlFilingsClient

OUT = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "filings"
TARGETS = {"VINCI": 3, "BOUYGUES": 1, "EIFFAGE": 1}  # company -> number of most recent filings
EXTRA_CONCEPTS = {
    # Vinci's headline revenue: an extension concept, kept to prove it is never mapped silently.
    "VINCI:Revenuefromcontractswithcustomersotherthanrevenuefromconcessionsubsidiaries"
    "derivedfromworkcarriedoutbynongroupcompanies",
}


def main() -> None:
    wanted = {c for item in LINE_ITEMS for c in item.concepts} | EXTRA_CONCEPTS
    client = XbrlFilingsClient()
    OUT.mkdir(parents=True, exist_ok=True)
    for name, count in TARGETS.items():
        for filing in Company(name, client=client).filings()[:count]:
            report = client.load_report(filing.id, filing.json_url)
            facts = {
                key: fact
                for key, fact in report["facts"].items()
                if fact["dimensions"].get("concept") in wanted
            }
            subset = {"documentInfo": report["documentInfo"], "facts": facts}
            path = OUT / f"{filing.id}.json"
            path.write_text(json.dumps(subset, indent=1, sort_keys=True), encoding="utf-8")
            print(f"{name} {filing.period_end}: {len(facts)} facts -> {path.name}")


if __name__ == "__main__":
    main()
