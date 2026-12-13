"""Regenerate the small test fixtures from real filings.

Keeps only the facts of concepts mapped in ``eurofin.concepts`` (dimensional ones included, to
test filtering), so fixtures stay small and the repo never contains full downloaded filings.
For Vinci, also keeps what full statements need: the non-dimensional facts of every line of the
three primary statements, their presentation (layout) and the IFRS labels of those lines only.

Usage:
    uv run python scripts/make_fixtures.py
"""

from __future__ import annotations

import json
from pathlib import Path

from eurofin import Company
from eurofin.concepts import LINE_ITEMS
from eurofin.filing import Filing
from eurofin.full_statements import load_layout, statement_roles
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


FULL_STATEMENTS = "VINCI"  # company whose full statements are tested offline


def write_layout(client: XbrlFilingsClient, filing: Filing) -> set[str]:
    """Write the trimmed layout and IFRS labels of ``filing``; return the concepts of its statements."""
    layout = load_layout(filing)
    roles = [r for kind in ("income", "balance", "cash_flow") for r in statement_roles(layout.roles, kind)]
    concepts = {c for r in roles for c in r.concepts()}
    company, standard = layout.labels
    key = f"{filing.id}-layout-v1"
    cached = client.cache.get(key) or {}
    cached["roles"] = [r for r in cached["roles"] if r["uri"] in {role.uri for role in roles}]
    cached["labels"] = {c: v for c, v in company.items() if c in concepts}
    (OUT / f"{key}.json").write_text(json.dumps(cached, indent=1, sort_keys=True), encoding="utf-8")
    version = filing.report()["documentInfo"]["namespaces"]["ifrs-full"].split("/")[-2]
    labels = {"labels": {c: v for c, v in standard.items() if c in concepts}}
    (OUT / f"ifrs-labels-{version}.json").write_text(
        json.dumps(labels, indent=1, sort_keys=True), encoding="utf-8"
    )
    return concepts


def main() -> None:
    wanted = {c for item in LINE_ITEMS for c in item.concepts} | EXTRA_CONCEPTS
    client = XbrlFilingsClient()
    OUT.mkdir(parents=True, exist_ok=True)
    presented = write_layout(client, Company(FULL_STATEMENTS, client=client).filings()[0])
    for name, count in {**TARGETS, **dict.fromkeys(EXTRA_FILINGS, 0)}.items():
        filings = Company(name, client=client).filings()[:count]
        filings += [f for f in Company(name, client=client).filings() if f.id in EXTRA_FILINGS.get(name, [])]
        for filing in filings:
            report = client.load_report(filing.id, filing.json_url)
            full = name == FULL_STATEMENTS
            facts = {
                key: fact
                for key, fact in report["facts"].items()
                if fact["dimensions"].get("concept") in wanted
                or (full and fact["dimensions"].get("concept") in presented and _plain(fact))
            }
            subset = {"documentInfo": report["documentInfo"], "facts": facts}
            path = OUT / f"{filing.id}.json"
            path.write_text(json.dumps(subset, indent=1, sort_keys=True), encoding="utf-8")
            print(f"{name} {filing.period_end}: {len(facts)} facts -> {path.name}")


def _plain(fact: dict[str, object]) -> bool:
    """A fact without dimensions (the only ones statements use)."""
    dims = fact["dimensions"]
    assert isinstance(dims, dict)
    return set(dims) <= {"concept", "entity", "period", "unit", "language"}


if __name__ == "__main__":
    main()
