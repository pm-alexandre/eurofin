"""Validate eurofin's numbers on many real companies.

For each company and each of its most recent annual filings, this checks accounting identities,
sign conventions, currency and coverage, then writes a Markdown report and a JSON file.
It downloads full filings (several MB each, cached), so the first run takes a while.

Usage:
    uv run python scripts/validate.py                       # default panel, 2 years each
    uv run python scripts/validate.py --years 3 --out report
    uv run python scripts/validate.py 213800WFQ334R8UXUG83  # specific LEIs or names
"""

from __future__ import annotations

import argparse
import json
import logging
import math
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path

import pandas as pd

from eurofin import Company
from eurofin.checks import check_statements
from eurofin.concepts import LINE_ITEMS
from eurofin.sources.xbrl_filings import XbrlFilingsClient

# Panel chosen for diversity: sectors (banks, insurers, industry, consumer, energy, tech),
# countries, currencies (EUR, DKK, SEK, USD...) and non-calendar fiscal years.
DEFAULT_PANEL = {
    # France
    "TotalEnergies": "529900S21EQ1BO4ESM68",
    "LVMH": "IOG4E947OATN0KJYSD45",
    "L'Oréal": "529900JI1GG6F7RKVI53",
    "Sanofi": "549300E9PC51EN656011",
    "Airbus": "MINO79WLOO247M1IL051",
    "Schneider Electric": "969500A1YF1XUYYXS284",
    "BNP Paribas": "R0MUWSFPU8MPRO8K5P83",
    "AXA": "F5WCUMTUM4RKZ1MAIE39",
    "Danone": "969500KMUQ2B6CBAF162",
    "Kering": "549300VGEJKB7SVUZR78",
    "Orange": "969500MCOONR8990S771",
    "Saint-Gobain": "NFONVGN05Z0FMN5PEC35",
    "Michelin": "549300SOSI58J6VIW052",
    "Capgemini": "96950077L0TN7BAROX36",
    "Vinci": "213800WFQ334R8UXUG83",
    "Bouygues": "969500MOCLNQFNZN0D63",
    # Germany
    "SAP": "529900D6BF99LW9R2E68",
    "Siemens": "W38RGI023J3WT1HWRP32",
    "Allianz": "529900K9B0N5BT694847",
    "BASF": "529900PM64WH8AF1E917",
    "Volkswagen": "529900NNUPAGGOMPXZ31",
    "Deutsche Telekom": "549300V9QSIG4WX4GJ96",
    "adidas": "549300JSX0Z4CW0V5023",
    # Netherlands / Belgium
    "ASML": "724500Y6DUVHQD6OXN27",
    "Philips": "H1FJE8H61JGM1JSGM897",
    "Heineken": "724500K5PTPSST86UQ23",
    "Ahold Delhaize": "724500C9GNBV20UYRX36",
    "Stellantis": "549300LKT9PW7ZIBDF31",
    "AB InBev (USD)": "5493008H3828EMEXB082",
    # Southern Europe
    "Enel": "WOCMU6HCI0OJWNPRZS33",
    "Eni": "BUCRF72VH5RBN7X3VL35",
    "Iberdrola": "5QK37QC7NWOJ8D7WVQ45",
    "Inditex (FY ends January)": "549300TTCXZOGZM2EY83",
    "Banco Santander": "5493006QMFDDMYWIAM13",
    # Nordics / UK
    "Novo Nordisk (DKK)": "549300DAQ1CVT6CXN342",
    "AB Volvo (SEK)": "549300HGV012CNC8JD22",
    "Nokia": "549300A0JPRWG1KI7U06",
    "Unilever": "549300MKFYEKVRWML317",
}

# Items whose absence is worth reporting (not an error: some companies do not tag them).
CORE_ITEMS = [
    "net_income",
    "net_income_attributable_to_parent",
    "total_assets",
    "total_equity",
    "operating_cash_flow",
]


class _Collector(logging.Handler):
    def __init__(self) -> None:
        super().__init__(logging.WARNING)
        self.messages: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        if record.name.startswith("eurofin.filing"):
            self.messages.append(record.getMessage())


@dataclass
class Result:
    query: str
    company: str = ""
    lei: str = ""
    years: list[int] = field(default_factory=list)
    currencies: list[str] = field(default_factory=list)
    coverage: float = 0.0
    failures: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    error: str = ""


def check_company(query: str, years: int, client: XbrlFilingsClient) -> Result:
    result = Result(query=query)
    collector = _Collector()
    logging.getLogger("eurofin").addHandler(collector)
    try:
        company = Company(query, client=client)
        result.company, result.lei = company.name, company.lei
        fin = company.financials(years=years)
        statements = [
            fin.income_statement(include_empty=True),
            fin.balance_sheet(include_empty=True),
            fin.cash_flow(include_empty=True),
        ]
    except Exception as exc:  # noqa: BLE001 - report every failure, keep going
        result.error = f"{type(exc).__name__}: {exc}"
        return result
    finally:
        logging.getLogger("eurofin").removeHandler(collector)

    table = pd.concat([s.to_df() for s in statements])
    result.years = [int(y) for y in table.columns]
    result.currencies = sorted({c for s in statements for c in s.currencies})
    result.coverage = round(float(table.notna().to_numpy().mean()) * 100, 1)
    result.warnings += collector.messages

    # Same checks as the library (`Financials.check()`): identities, signs, years, currency.
    result.failures += [str(issue) for issue in check_statements(statements)]
    for year in table.columns:
        for item in CORE_ITEMS:
            if math.isnan(table.loc[item, year]):
                result.warnings.append(f"{year}: missing {item}")
    return result


def write_report(results: list[Result], out: Path) -> None:
    out.with_suffix(".json").write_text(json.dumps([asdict(r) for r in results], indent=2), encoding="utf-8")
    lines = [
        "# eurofin validation report",
        "",
        f"{len(results)} companies, {len(LINE_ITEMS)} line items.",
        "",
        "| Company | Years | Currency | Coverage % | Failures | Warnings |",
        "|---|---|---|---|---|---|",
    ]
    for r in results:
        if r.error:
            lines.append(f"| {r.company or r.query} | | | | ERROR: {r.error} | |")
            continue
        years = f"{r.years[0]}-{r.years[-1]}" if r.years else ""
        cells = [r.company, years, "/".join(r.currencies), r.coverage, len(r.failures), len(r.warnings)]
        lines.append("| " + " | ".join(str(c) for c in cells) + " |")
    lines += ["", "## Details", ""]
    for r in results:
        if r.failures or r.warnings or r.error:
            lines.append(f"### {r.company or r.query}")
            lines += [f"- FAIL {f}" for f in r.failures]
            lines += [f"- warn {w}" for w in r.warnings]
            if r.error:
                lines.append(f"- ERROR {r.error}")
            lines.append("")
    out.with_suffix(".md").write_text("\n".join(lines), encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("companies", nargs="*", help="Names or LEIs (default: built-in panel).")
    parser.add_argument("--years", type=int, default=2)
    parser.add_argument("--out", type=Path, default=Path("validation_report"))
    args = parser.parse_args()

    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    queries = args.companies or list(DEFAULT_PANEL.values())
    client = XbrlFilingsClient()
    results = []
    for i, query in enumerate(queries, 1):
        result = check_company(query, args.years, client)
        status = (
            "ERROR" if result.error else f"{len(result.failures)} failures, {len(result.warnings)} warnings"
        )
        print(f"[{i}/{len(queries)}] {result.company or query}: {status}", flush=True)
        results.append(result)
        write_report(results, args.out)  # keep partial results if interrupted
    print(f"Report written to {args.out.with_suffix('.md')}")


if __name__ == "__main__":
    main()
