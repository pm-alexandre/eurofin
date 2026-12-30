# eurofin

[![CI](https://github.com/pm-alexandre/eurofin/actions/workflows/ci.yml/badge.svg)](https://github.com/pm-alexandre/eurofin/actions/workflows/ci.yml)
[![PyPI](https://img.shields.io/pypi/v/eurofin)](https://pypi.org/project/eurofin/)
[![Python](https://img.shields.io/pypi/pyversions/eurofin)](https://pypi.org/project/eurofin/)
[![Licence: MIT](https://img.shields.io/badge/licence-MIT-blue)](https://github.com/pm-alexandre/eurofin/blob/main/LICENSE)

**Financial statements of European companies, listed or not, in two lines of Python.**

Income statement, balance sheet and cash flow as clean pandas tables, straight from official
sources: the ESEF annual reports of listed groups (except Germany, Ireland and Bulgaria), and the
national registries of 11 countries for unlisted companies. Every number keeps its source next to it; nothing is ever
estimated. [Click through real figures on the website](https://pm-alexandre.github.io/eurofin/).

> [!NOTE]
> **29 December 2026:** filings.xbrl.org, the source for listed groups, is slow and often not responding, so the
> Vinci example below may fail for now. Unlisted companies do not depend on it: try
> `eurofin show DK:54562519` (LEGO).

![eurofin in a terminal: an income statement, a comparison of three companies and a data check](https://raw.githubusercontent.com/pm-alexandre/eurofin/main/docs/assets/demo.gif)

```powershell
pip install eurofin
```

```python
from eurofin import Company

Company("Vinci").financials().income_statement()
```

```
<Statement VINCI — income (EUR millions; per-share items in EUR)>
fiscal_year                          2023    2024    2025
item
revenue                            69,619  72,459  75,372
operating_income                    8,071   8,783   9,364
share_of_associates                   111     219     300
income_tax                         -1,917  -2,102  -2,661
net_income                          5,102   5,274   5,275
net_income_attributable_to_parent   4,702   4,863   4,903
net_income_attributable_to_nci        400     410     372
eps_basic                            8.28    8.53    8.76
eps_diluted                          8.18    8.43    8.65
```

Printing shows millions for readability; `.to_df()` and exports always use full units.

**Try it without installing anything:** the [tour notebook](https://github.com/pm-alexandre/eurofin/blob/main/notebooks/eurofin_tour.ipynb) runs in your browser on
[Google Colab](https://colab.research.google.com/github/pm-alexandre/eurofin/blob/main/notebooks/eurofin_tour.ipynb): statements, ratios, a chart, unlisted companies and a country ranking.

## Why eurofin

- **Listed and unlisted.** Listed groups whose ESEF report is on filings.xbrl.org, by name, ticker
  or LEI, and millions of unlisted companies from the registries of France, the UK, Denmark,
  Norway, Belgium, Luxembourg, Finland, Estonia, Latvia, Slovakia and Romania.
- **Numbers you can trust.** Every value keeps its XBRL concept, unit, period and filing. A
  missing figure is empty, never guessed. `check()` reports what does not add up in the
  published data instead of hiding it.
- **Comparable.** The same ~30 standard items for every company (`revenue`, `net_income`,
  `total_assets`...), plus ratios, comparisons and country-wide rankings.
- **Where you work.** pandas, Excel (or the clipboard), Jupyter, a command line, and an MCP
  server so Claude can answer questions with real figures.
- **Free and official.** Public sources only; one needs a free account (INPI for France), one a
  free key (Companies House for the UK).

## Unlisted companies too

![eurofin in a terminal: LEGO's accounts from the Danish registry, the largest Estonian companies, and Electrabel's accounts from the National Bank of Belgium](https://raw.githubusercontent.com/pm-alexandre/eurofin/main/docs/assets/registries.gif)

Write the country before the registry number, or before the name (version 0.8.0 or later):

```powershell
eurofin show DK:54562519     # LEGO, from the Danish registry
eurofin show LV:lidl         # Lidl's Latvian company, by name
eurofin find tallink         # not sure where? search several sources at once
```

**Nothing to install:** [look up an Estonian or Latvian company online](https://pm-alexandre.github.io/eurofin/lookup/),
compare it with others and share the link.

When several companies share a name, eurofin lists them instead of picking one. Denmark needs free
credentials to search by name, and Romania takes numbers only.

France needs a free account and the UK a free key; the other registries need nothing.
[Every country, with its years and number format](https://pm-alexandre.github.io/eurofin/coverage/)

## Four things to try

**Compare companies**

```python
from eurofin import compare

compare(["Vinci", "Inditex", "Stellantis"], "operating_margin")  # any line item or ratio
```

**Rank a whole country**, listed or not

```python
from eurofin import screen

screen("EE", "revenue", year=2024, top=20)  # the 20 largest Estonian companies
screen("EE", since=2019, min_revenue=50e6)  # the fastest-growing ones (version 0.8.0 or later)
```

**Send it to a spreadsheet**

```powershell
eurofin show vinci --copy                  # then Ctrl+V in Excel or Google Sheets
eurofin show vinci -s all -o vinci.xlsx    # the three statements in one workbook
```

**Measure growth** (version 0.8.0 or later), as an amount and in %, from the year you choose

```powershell
eurofin compare EE:selver "EE:maxima eesti" "EE:rimi eesti food" -m revenue --from 2019 --growth
```

**Draw a chart** (version 0.8.0 or later), after `pip install "eurofin[charts]"`

```powershell
eurofin compare LV:40203023760 LV:40003053029 LV:40003520643 -m net_income --from 2019 -o latvia.png
```

![Net income of Lidl, Rimi and Maxima in Latvia, 2019 to 2025, drawn by eurofin](https://raw.githubusercontent.com/pm-alexandre/eurofin/main/docs/assets/chart.png)

`eurofin help` lists every command. No installation? `uvx eurofin show vinci` works too.

## Ask Claude

<!-- mcp-name: io.github.pm-alexandre/eurofin -->

eurofin includes an MCP server, so Claude can answer with real figures and their source. Install
[uv](https://docs.astral.sh/uv/) first.

**Claude Code** (needs Python 3.12 or later): add the plugin with these two commands, one after
the other.

```
/plugin marketplace add pm-alexandre/eurofin
```

```
/plugin install eurofin@eurofin
```

**Claude Desktop**: add this to `claude_desktop_config.json`, then restart Claude Desktop.

```json
{
  "mcpServers": {
    "eurofin": {
      "command": "uvx",
      "args": ["eurofin", "mcp"]
    }
  }
}
```

Then ask: *"Compare Vinci, Inditex and Stellantis revenue over the last three years."*
[Every tool](https://pm-alexandre.github.io/eurofin/mcp/)

## Documentation

[Python API](https://pm-alexandre.github.io/eurofin/python-api/) · [Command line](https://pm-alexandre.github.io/eurofin/cli/) · [Countries and sources](https://pm-alexandre.github.io/eurofin/coverage/) · [Report text and notes](https://pm-alexandre.github.io/eurofin/report-text/) · [How numbers are produced](https://pm-alexandre.github.io/eurofin/data/) · [Development](https://pm-alexandre.github.io/eurofin/development/)

eurofin is in beta. A company missing, a figure that looks wrong, a country you need?
[Open an issue](https://github.com/pm-alexandre/eurofin/issues).

## Licence

MIT. Sources include the National Bank of Belgium and STATEC – Centrale des bilans (CC BY 4.0);
each country's page gives its source and licence.
