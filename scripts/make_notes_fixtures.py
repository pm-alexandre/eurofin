"""Regenerate the annual-report text fixtures (``tests/fixtures/notes``) from real ESEF reports.

Keeps, for two reports whose notes are laid out differently (ASML: block elements; Novo
Nordisk: lines placed with CSS, as converted from PDF), the facts describing the entity and a
few notes only, so the fixtures stay small.

Usage:
    uv run python scripts/make_notes_fixtures.py
"""

from __future__ import annotations

import json
from pathlib import Path

from eurofin import Company
from eurofin.notes import ENTITY_CONCEPTS

OUT = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "notes"
NOTES = {
    "ifrs-full:DisclosureOfIncomeTaxExplanatory",
    "ifrs-full:DescriptionOfAccountingPolicyForIncomeTaxExplanatory",
    "ifrs-full:StatementOfIFRSCompliance",
    "ifrs-full:DisclosureOfAuthorisationOfFinancialStatementsExplanatory",
    "ifrs-full:DisclosureOfGoodwillExplanatory",
}
TARGETS = {"ASML": "asml", "Novo Nordisk A/S": "novo"}
MAX_CHARS = 100_000  # longer notes are left out of the fixtures


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    keep = NOTES | set(ENTITY_CONCEPTS.values())
    for query, stem in TARGETS.items():
        company = Company(query)
        filing = company.annual_report()
        report = filing.report()
        facts = {
            key: fact
            for key, fact in report["facts"].items()
            if fact["dimensions"].get("concept") in keep
            and "unit" not in fact["dimensions"]
            and len(str(fact.get("value"))) <= MAX_CHARS
        }
        meta = {
            "lei": filing.lei,
            "id": filing.id,
            "period_end": filing.period_end.isoformat(),
            "viewer_url": filing.viewer_url,
        }
        path = OUT / f"{stem}.json"
        path.write_text(json.dumps({"meta": meta, "facts": facts}, ensure_ascii=False), encoding="utf-8")
        print(f"{path.name}: {company.name} {filing.fiscal_year}, {len(facts)} facts")


if __name__ == "__main__":
    main()
