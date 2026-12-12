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
# company name or LEI -> number of most recent filings to keep
TARGETS = {
    "VINCI": 3,
    "BOUYGUES": 1,
    "EIFFAGE": 1,
    "IOG4E947OATN0KJYSD45": 2,  # LVMH: its FY2023 report has a sign error on NCI net income
    "H1FJE8H61JGM1JSGM897": 1,  # Philips: continuing-operations cash flow only
    "529900S21EQ1BO4ESM68": 1,  # TotalEnergies: reports in USD
    "724500C9GNBV20UYRX36": 5,  # Ahold Delhaize: 52/53-week years closing between 28 Dec and 2 Jan
}
# Specific filings by id (interim reports, unusual closing dates).
EXTRA_FILINGS = {
    "549300DAQ1CVT6CXN342": [
        "27965",
        "25919",
        "24884",
        "24266",
        "17554",
    ],  # Novo Nordisk: 3 interims + 2 annual
}
EXTRA_CONCEPTS = {
    # Vinci's headline revenue: an extension concept, kept to prove it is never mapped silently.
    "VINCI:Revenuefromcontractswithcustomersotherthanrevenuefromconcessionsubsidiaries"
    "derivedfromworkcarriedoutbynongroupcompanies",
}


def main() -> None:
    wanted = {c for item in LINE_ITEMS for c in item.concepts} | EXTRA_CONCEPTS
    client = XbrlFilingsClient()
    OUT.mkdir(parents=True, exist_ok=True)
    for name, count in {**TARGETS, **dict.fromkeys(EXTRA_FILINGS, 0)}.items():
        filings = Company(name, client=client).filings()[:count]
        filings += [f for f in Company(name, client=client).filings() if f.id in EXTRA_FILINGS.get(name, [])]
        for filing in filings:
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
