"""Regenerate the Slovak test fixtures from the Register of Financial Statements (RÚZ, CC0).

Keeps, for one company, its register record (id, IČO, name, statement ids), the records of its
annual statements in the years kept, and the cells of their Slovak GAAP forms. Addresses,
title pages and attachments are dropped. Other statements' ids are dropped from the record.

Usage:
    uv run python scripts/make_slovak_fixtures.py
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx

from eurofin.sources.ruz import API, TEMPLATES, USER_AGENT

OUT = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "ruz"
# OLO a.s. (Bratislava's municipal waste company), standard form "Úč POD": 2023 to 2025.
ICO, YEARS = "00681300", ("2023-12", "2024-12", "2025-12")
ENTITY_FIELDS = ("id", "ico", "nazovUJ", "pravnaForma", "konsolidovana", "idUctovnychZavierok")
STATEMENT_FIELDS = ("id", "idUJ", "obdobieOd", "obdobieDo", "typ", "datumPodania", "konsolidovana")


def get(client: httpx.Client, path: str, **params: Any) -> dict[str, Any]:
    resp = client.get(f"{API}/{path}", params=params)
    resp.raise_for_status()
    return dict(resp.json())


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    with httpx.Client(timeout=60, headers={"User-Agent": USER_AGENT}) as client:
        ids = get(client, "uctovne-jednotky", **{"zmenene-od": "2000-01-01", "ico": ICO})["id"]
        entity = next(e for i in ids if (e := get(client, "uctovna-jednotka", id=i)).get("ico") == ICO)
        kept = []
        for sid in entity["idUctovnychZavierok"]:
            record = get(client, "uctovna-zavierka", id=sid)
            if record.get("obdobieDo") not in YEARS or record.get("typ") != "Riadna":
                continue
            reports = []
            for rid in record["idUctovnychVykazov"]:
                report = get(client, "uctovny-vykaz", id=rid)
                if report.get("idSablony") not in TEMPLATES:
                    continue
                tables = [{"data": t["data"]} for t in report["obsah"]["tabulky"]]
                report = {"id": rid, "idSablony": report["idSablony"], "obsah": {"tabulky": tables}}
                (OUT / f"uctovny-vykaz-{rid}.json").write_text(json.dumps(report), encoding="utf-8")
                reports.append(rid)
            statement = {k: record[k] for k in STATEMENT_FIELDS if k in record} | {
                "idUctovnychVykazov": reports
            }
            (OUT / f"uctovna-zavierka-{sid}.json").write_text(json.dumps(statement), encoding="utf-8")
            kept.append(sid)
        entity = {k: entity[k] for k in ENTITY_FIELDS if k in entity} | {"idUctovnychZavierok": kept}
        (OUT / "uctovna-jednotka.json").write_text(json.dumps(entity, ensure_ascii=False), encoding="utf-8")
        print(f"{len(kept)} statements written to {OUT}")


if __name__ == "__main__":
    main()
