# Quick start

**European company financial statements in two lines of Python.**

eurofin reads the official ESEF (XBRL) annual reports that EU-listed companies must publish,
via the free [filings.xbrl.org](https://filings.xbrl.org) service, and turns them into clean
pandas tables, with the source XBRL concept kept next to every number.

![eurofin in a terminal: an income statement, a comparison of three companies and a data check](assets/demo.gif)

Unlisted companies too, from [11 national registries](coverage.md):

![eurofin in a terminal: LEGO's accounts from the Danish registry, the largest Estonian companies, and Electrabel's accounts from the National Bank of Belgium](assets/registries.gif)

```python
from eurofin import Company

Company("Vinci").financials().income_statement()
```

```text
<Statement VINCI — income (EUR millions; per-share items in EUR)>
fiscal_year                          2023    2024    2025
item
revenue                            69,619  72,459  75,372
operating_income                    8,071   8,783   9,364
net_income_attributable_to_parent   4,702   4,863   4,903
eps_basic                            8.28    8.53    8.76
...
```

Try it without installing anything: the [tour notebook](https://github.com/pm-alexandre/eurofin/blob/main/notebooks/eurofin_tour.ipynb) runs on
[Google Colab](https://colab.research.google.com/github/pm-alexandre/eurofin/blob/main/notebooks/eurofin_tour.ipynb).

Three ways to use it:

- **[Python API](python-api.md)**: DataFrames, exports to CSV, Excel and JSON,
  and [charts](python-api.md#charts) from version 0.8.0.
- **[Command line](cli.md)**: `eurofin show vinci`, `eurofin compare vinci inditex stellantis --metric revenue`.
- **[MCP server](mcp.md)**: give Claude Desktop (or any MCP client) access to company financials.

## Installation

```bash
pip install eurofin
eurofin show vinci
```

Or run it without installing anything, with [uv](https://docs.astral.sh/uv/): `uvx eurofin show vinci`.

eurofin is in beta: [open an issue](https://github.com/pm-alexandre/eurofin/issues) if something looks wrong.
