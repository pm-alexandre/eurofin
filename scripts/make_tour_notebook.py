"""Build and run ``notebooks/eurofin_tour.ipynb``, the demo notebook linked from the README.

The notebook is generated from the cells below, then executed so that GitHub and Colab show
real outputs. Every source it uses needs no account or key.

Usage:
    uv run --with matplotlib python scripts/make_tour_notebook.py
"""

from __future__ import annotations

import argparse
from pathlib import Path

import nbformat
from nbclient import NotebookClient

REPO = "pm-alexandre/eurofin"
PATH = "notebooks/eurofin_tour.ipynb"
COLAB = f"https://colab.research.google.com/github/{REPO}/blob/main/{PATH}"

CELLS: list[tuple[str, str]] = [
    (
        "md",
        f"""# A tour of eurofin

Financial statements of European companies, listed or not, as clean pandas tables.

[![Open in Colab](https://colab.research.google.com/assets/colab-badge.svg)]({COLAB})

Every source used here is public and needs no account: the ESEF annual reports of EU-listed
groups (via [filings.xbrl.org](https://filings.xbrl.org)) and the national registries of
Denmark, Belgium, Norway and Estonia. Amounts are in full currency units; tables print them
in millions.""",
    ),
    (
        "code",
        """import importlib.util

if importlib.util.find_spec("eurofin") is None:  # on Colab
    %pip install -q eurofin""",
    ),
    ("md", "## 1. A listed group in two lines"),
    (
        "code",
        """from eurofin import Company

inditex = Company("Inditex")  # the usual name; the registered one is INDUSTRIA DE DISEÑO TEXTIL
fin = inditex.financials(years=3)
fin.income_statement()""",
    ),
    ("code", "fin.balance_sheet()"),
    ("code", "fin.cash_flow()"),
    (
        "md",
        """Hover a value to see its XBRL concept and period. The same information is in a table:
every value keeps its concept, the value as tagged, the sign applied, unit, decimals and
report.""",
    ),
    ("code", "fin.income_statement().details.head(6)"),
    ("md", "## 2. Ratios, from fixed formulas"),
    ("code", "fin.ratios()"),
    ("md", "A ratio is empty when one of its inputs is not reported: it is never estimated."),
    ("md", "## 3. Compare companies"),
    (
        "code",
        """from eurofin import compare

compare(["Inditex", "Stellantis", "Vinci", "Iberdrola"], "revenue", start=2023, end=2024).div(1e6).round()""",
    ),
    (
        "code",
        """names = ["Inditex", "Stellantis", "Vinci", "Iberdrola"]
margins = compare(names, "net_margin", start=2022, end=2024)
margins.index = names  # short names for the chart
(margins * 100).plot.bar(title="Net margin (%)", rot=0, figsize=(9, 4)).set_xlabel("");""",
    ),
    ("md", "## 4. One item over every report available"),
    (
        "code",
        """history = Company("Vinci").facts("revenue")
history[["value", "concept", "period_end", "filing_id"]]""",
    ),
    (
        "md",
        """## 5. Numbers you can trust

`check()` reports what does not add up in the published data. Values are never corrected,
and a figure that is not reported stays empty.""",
    ),
    (
        "code",
        """for issue in Company("LVMH").financials(years=3).check():
    print(issue)""",
    ),
    (
        "md",
        """## 6. Unlisted companies, from national registries

Write the country before the registry number, or use the class of the country.
LEGO is not listed: its accounts come from the Danish business register.""",
    ),
    (
        "code",
        """from eurofin import DanishCompany

lego = DanishCompany("54562519")
lego.financials(years=3).income_statement()""",
    ),
    (
        "code",
        """from eurofin import BelgianCompany

electrabel = BelgianCompany("0403170701")  # from the National Bank of Belgium
electrabel.financials(years=2).balance_sheet()""",
    ),
    ("md", "Search every source at once:"),
    (
        "code",
        """from eurofin import find_company

find_company("equinor", sources=["listed", "NO"])  # every source when sources is left out""",
    ),
    ("md", "## 7. Rank a whole country"),
    (
        "code",
        """from eurofin import screen

screen("EE", "revenue", top=10)  # the 10 largest Estonian companies""",
    ),
    ("md", "## 8. The text of annual reports"),
    (
        "code",
        """notes = Company("Vinci").notes()
notes.search("goodwill")""",
    ),
    ("md", "## 9. Export"),
    (
        "code",
        """fin.to_excel("inditex.xlsx")  # the three statements and their sources, one sheet each
fin.income_statement().to_df(millions=True).round(1)""",
    ),
    (
        "md",
        """## Next

- `eurofin help` and `eurofin countries` from a terminal
- [Documentation](https://github.com/pm-alexandre/eurofin#readme): French companies (free
  INPI account), UK companies (free Companies House key), the MCP server for Claude""",
    ),
]


def build() -> nbformat.NotebookNode:
    """Return the notebook built from ``CELLS``, not yet executed."""
    nb = nbformat.v4.new_notebook()
    nb.metadata["kernelspec"] = {"name": "python3", "display_name": "Python 3", "language": "python"}
    nb.metadata["language_info"] = {"name": "python"}
    for kind, source in CELLS:
        cell = nbformat.v4.new_markdown_cell(source) if kind == "md" else nbformat.v4.new_code_cell(source)
        nb.cells.append(cell)
    return nb


def drop_retry_messages(nb: nbformat.NotebookNode) -> None:
    """Remove the transient "retrying in 1s" network warnings from the saved outputs."""
    for cell in nb.cells:
        if cell.cell_type == "code":
            cell.outputs = [
                o for o in cell.outputs if not (o.output_type == "stream" and "retrying in" in o.text)
            ]


def main() -> None:
    """Build, execute and save the notebook."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", default=PATH)
    parser.add_argument("--no-run", action="store_true", help="save without executing")
    args = parser.parse_args()
    nb = build()
    out = Path(args.out)
    if not args.no_run:
        NotebookClient(
            nb, timeout=600, kernel_name="python3", resources={"metadata": {"path": "."}}
        ).execute()
        Path("inditex.xlsx").unlink(missing_ok=True)
        drop_retry_messages(nb)
    out.parent.mkdir(parents=True, exist_ok=True)
    nbformat.write(nb, out)


if __name__ == "__main__":
    main()
