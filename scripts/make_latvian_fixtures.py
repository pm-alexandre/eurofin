"""Regenerate the Latvian test fixtures from the Register of Enterprises' open data (CC0).

Keeps, for one company, its register record (number, name, legal form, dates: no address), the
headers of its annual reports in the years kept, and their balance sheet, income statement and
cash flow statement rows, as the portal's DataStore API returns them.

Usage:
    uv run python scripts/make_latvian_fixtures.py
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx

from eurofin.sources.ur import API, REGISTER, REPORTS, TABLES, USER_AGENT

OUT = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "ur"
# Latvenergo AS: company (UGP) and group (UKGP) reports 2023-2025, rounded to thousands, and the
# 2011 company report, in lats and rounded to units.
REGCODE, YEARS = "40003032949", {2011, 2023, 2024, 2025}
REGISTER_FIELDS = ("regcode", "name", "type", "type_text", "registered", "terminated")


def rows(client: httpx.Client, resource: str, filters: dict[str, Any]) -> list[dict[str, Any]]:
    params = {"resource_id": resource, "filters": json.dumps(filters), "limit": 1000}
    resp = client.get(API, params=params)
    resp.raise_for_status()
    return list(resp.json()["result"]["records"])


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    with httpx.Client(timeout=120, headers={"User-Agent": USER_AGENT}) as client:
        register = [
            {k: r.get(k) for k in REGISTER_FIELDS} for r in rows(client, REGISTER, {"regcode": REGCODE})
        ]
        reports = [
            r
            for r in rows(client, REPORTS, {"legal_entity_registration_number": REGCODE})
            if r["year"] in YEARS
        ]
        ids = [r["id"] for r in reports]
        data = {"register": register, "reports": reports}
        for kind, resource in TABLES.items():
            data[kind] = rows(client, resource, {"statement_id": ids})
    (OUT / f"{REGCODE}.json").write_text(json.dumps(data, ensure_ascii=False, indent=0), encoding="utf-8")
    print(f"{len(reports)} reports written to {OUT}")


if __name__ == "__main__":
    main()
