"""Regenerate the Estonian open data fixtures (``tests/fixtures/ariregister``) from the real files.

Keeps the rows of a few companies only, as small CSV files the tests zip and serve like the
register's website:

- Horticom OÜ (10003666): company and group figures, Estonian GAAP (XBRL elements);
- Aktsiaselts Tallink Grupp (10238429): an IFRS filer, PDF figures only (2022 checked against its
  ESEF report);
- in the register file, a few companies named "Tallink" for name search (no sole trader).

Usage:
    uv run python scripts/make_estonian_fixtures.py
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from eurofin.sources.ariregister import AriregisterClient, _read_zipped_csv

OUT = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "ariregister"
CODES = ["10003666", "10238429"]
YEARS = [2022, 2023, 2024, 2025]
SEARCH_CODES = ["10238429", "10710010", "14414082", "10003666"]


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    client = AriregisterClient()
    links = client.links()
    general = _read_zipped_csv(client._get(links["general"]), dtype=str)
    general = general[general["registrikood"].isin(CODES)]
    general.to_csv(OUT / "general.csv", sep=";", index=False)
    ids = set(pd.to_numeric(general["report_id"]).dropna().astype(int))
    ids |= set(pd.to_numeric(general["taidetud_aruanne_report_id"]).dropna().astype(int))
    for year in YEARS:
        elements = _read_zipped_csv(client._get(links[f"elements-{year}"]), dtype=str)
        elements = elements[pd.to_numeric(elements["report_id"]).isin(ids)]
        elements.to_csv(OUT / f"elements-{year}.csv", sep=";", index=False)
        print(f"elements-{year}: {len(elements)} rows")
    register = _read_zipped_csv(client._get(links["register"]), dtype=str, encoding="utf-8-sig")
    register = register[register["ariregistri_kood"].isin(SEARCH_CODES)]
    columns = ["nimi", "ariregistri_kood", "ettevotja_oiguslik_vorm", "ettevotja_staatus_tekstina"]
    register[[*columns, "ettevotja_esmakande_kpv"]].to_csv(OUT / "register.csv", sep=";", index=False)
    print(f"general: {len(general)} reports; register: {len(register)} companies")


if __name__ == "__main__":
    main()
