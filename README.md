# eurofin

[![CI](https://github.com/pm-alexandre/eurofin/actions/workflows/ci.yml/badge.svg)](https://github.com/pm-alexandre/eurofin/actions/workflows/ci.yml)
[![PyPI](https://img.shields.io/pypi/v/eurofin)](https://pypi.org/project/eurofin/)
[![Python](https://img.shields.io/pypi/pyversions/eurofin)](https://pypi.org/project/eurofin/)
[![Licence: MIT](https://img.shields.io/badge/licence-MIT-blue)](https://github.com/pm-alexandre/eurofin/blob/main/LICENSE)

**Financial statements of European companies, listed or not, in two lines of Python.**

Income statement, balance sheet and cash flow as clean pandas tables, straight from official
sources: the ESEF annual reports of every EU-listed group, and the national registries of 11
countries for unlisted companies. Every number keeps its source next to it; nothing is ever
estimated.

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

- **Listed and unlisted.** Every EU-listed group that publishes an ESEF report, by name, ticker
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

Write the country before the registry number (`DK:54562519`), or search by name with
`eurofin find NAME`: it looks in every source at once. Country codes are ISO 3166-1 alpha-2
(`UK` and `EL` work too); `eurofin countries` lists them with the number format of each
registry, and `eurofin countries lu` shows how to look up a Luxembourg company.

| Companies | Look up by | Accounts | Years | Try it | Details |
|---|---|---|---|---|---|
| EU-listed groups (ESEF) | name, ticker, LEI | consolidated IFRS, full statements | 2020 onwards | `eurofin show inditex` | [usage](#usage) |
| France, every company | SIREN or name | statutory (French GAAP); group accounts when filed | 2017 onwards | `eurofin show 552081317` | [setup (free INPI account)](https://github.com/pm-alexandre/eurofin/blob/main/docs/french-companies.md) |
| United Kingdom, every company | `GB:` company number or name | UK GAAP accounts filed as iXBRL, company or group | 2010s onwards | `eurofin show GB:02897158 -s all` | [setup (free API key)](https://github.com/pm-alexandre/eurofin/blob/main/docs/uk-companies.md) |
| Denmark, every company | `DK:` CVR | company or group (Danish GAAP or IFRS) | about 2013 onwards | `eurofin show DK:54562519` (LEGO) | [details](https://github.com/pm-alexandre/eurofin/blob/main/docs/danish-companies.md) |
| Norway, every company | `NO:` organisation number or name | company or group | last 3 years filed | `eurofin show NO:923609016 --consolidated` (Equinor) | [details](https://github.com/pm-alexandre/eurofin/blob/main/docs/norwegian-companies.md) |
| Belgium, every company | `BE:` enterprise number or name | statutory (Belgian GAAP) | filed from 2022 | `eurofin show BE:0403170701` (Electrabel) | [details](https://github.com/pm-alexandre/eurofin/blob/main/docs/belgian-companies.md) |
| Luxembourg, every company | `LU:` RCS number or name | statutory (Luxembourg GAAP) | 2012 onwards | `eurofin show LU:B10807` (RTL Group) | [details](https://github.com/pm-alexandre/eurofin/blob/main/docs/luxembourg-companies.md) |
| Finland | `FI:` Business ID or name | statutory, statements filed digitally | 2021 onwards | `eurofin show FI:0681365-1` | [details](https://github.com/pm-alexandre/eurofin/blob/main/docs/finnish-companies.md) |
| Estonia, every company | `EE:` registry code or name | key figures, company or group | 2019 onwards | `eurofin screen EE -n 20` | [details](https://github.com/pm-alexandre/eurofin/blob/main/docs/estonian-companies.md) |
| Latvia, every company | `LV:` registration number or name | company or group | 2006 onwards | `eurofin show LV:40003032949` (Latvenergo) | [details](https://github.com/pm-alexandre/eurofin/blob/main/docs/latvian-companies.md) |
| Slovakia, every company | `SK:` IČO | statutory (Slovak GAAP forms) | 2014 onwards | `eurofin show SK:00681300` | [details](https://github.com/pm-alexandre/eurofin/blob/main/docs/slovak-companies.md) |
| Romania, every company | `RO:` fiscal code (CUI) | key figures of the company's accounts | 2019 onwards | `eurofin show RO:160796` (Dacia) | [details](https://github.com/pm-alexandre/eurofin/blob/main/docs/romanian-companies.md) |

> **Group or company?** A name or ticker gives a listed group's **consolidated** accounts
> (IFRS); a registry number gives the accounts of **one legal entity** (local GAAP), unless
> you ask for the group's with `--consolidated` where the registry has them. For a listed group
> they differ: in 2024 Michelin's parent company (SIREN 855200887) made €1.2bn net income, the
> group €1.9bn. `eurofin compare michelin 855200887 -m net_income` shows both rows and warns
> that they are not like for like.

Luxembourg's first look-up downloads the yearly open-data files it needs once (about 250 MB
each, kept as 20 MB). Why each registry was chosen, and why Spain, Italy, Germany and others
are covered for their listed groups only: [other registries](https://github.com/pm-alexandre/eurofin/blob/main/docs/registries.md).
Sources include the National Bank of Belgium and STATEC – Centrale des bilans (CC BY 4.0); each
country's page gives its source and licence.

> Status: beta (v0.7). Feedback and issues welcome.

## Installation

```powershell
pip install eurofin
```

Then, to find your way around:

```powershell
eurofin help        # every command at a glance, grouped by what it is for
eurofin countries   # country codes, and how to write a company's registry number
```

Or run the command line without installing anything, with [uv](https://docs.astral.sh/uv/):

```powershell
uvx eurofin show vinci
```

From source:

```powershell
git clone https://github.com/pm-alexandre/eurofin
cd eurofin
uv sync
```

## Usage

```python
from eurofin import Company

vinci = Company("Vinci")  # name (case and accents ignored) or LEI
fin = vinci.financials(years=3)  # last 3 annual reports
fin = vinci.financials(start=2021, end=2024)  # or a range of fiscal years

fin.income_statement().to_df()  # pandas DataFrame: rows = items, columns = fiscal years
fin.balance_sheet().to_excel("vinci.xlsx")  # sheet "statement" + sheet "details" (provenance)
fin.cash_flow().to_csv("vinci_cash_flow.csv")
fin.income_statement().to_clipboard(millions=True, decimal=",")  # then Ctrl+V in Excel
fin.income_statement().details  # concept, raw XBRL value, unit, decimals, period, filing id
fin.income_statement(full=True).to_df()  # every line, as the company presents it
fin.ratios().to_df()  # margins, returns, structure, cash flow (formulas in .formulas)
```

In a Jupyter notebook, `fin`, a statement or `fin.ratios()` displays as a readable table;
hover a value to see its XBRL concept, period and unit.

The standard statements give the same ~30 items for every company, ready to compare.
`full=True` gives every line of the published statement instead: the company's own lines,
order, subtotals and signs (expenses shown negative when the report puts them in brackets),
with each line's XBRL concept in `.outline` and `.details`.

Find a company by name, stock ticker or LEI: `Company("Vinci")`, `Company("DG.PA")`,
`Company("MC")`, or its usual name: `Company("Inditex")` finds "INDUSTRIA DE DISEÑO TEXTIL".
`Company("Total")` matches several companies: the error lists them with
their LEI. Narrow a search with `Company("Eiffage", country="FR")`. US companies are not
covered: use [EdgarTools](https://github.com/dgunning/edgartools) for them.

Long history of one item, over every annual report available:

```python
vinci.facts("revenue")  # value, XBRL concept, period and filing id of each fiscal year
```

Compare companies:

```python
from eurofin import compare

compare(["Vinci", "Bouygues", "Eiffage"], "revenue")  # rows = companies, columns = fiscal years
compare(["Vinci", "Bouygues", "Eiffage"], "operating_margin")  # ratios too
```

The latest reports filed across Europe, newest first (annual and interim):

```python
from eurofin import latest_filings

latest_filings("FR", limit=20)  # company, LEI, closing date, date added, link
latest_filings("DK", year=2025, limit=500)  # every Danish report of fiscal 2025
```

Not sure where a company is listed or registered? Search everywhere at once:

```python
from eurofin import find_company

find_company("tallink")  # listed (LEI) and national registries (SIREN, FI:, LV:, EE:...), with ids
```

Rank every company of a country, listed or not, by one figure (Estonia and Latvia, where every
company's accounts are open data):

```python
from eurofin import screen

screen("EE", "revenue", year=2024, top=20)  # the 20 largest Estonian companies by revenue
screen("LV", "net_income", ascending=True)  # the largest losses in Latvia, latest year
screen("EE", "net_margin", min_revenue=10e6)  # the most profitable, among companies above EUR 10m
```

Read the annual report itself: the notes to the accounts as text, what the company says about
itself, and a link to the report.

```python
notes = vinci.notes()  # notes of the latest annual report (or vinci.notes(2024))
notes.search("goodwill")  # notes whose title matches
print(notes["income tax"].text)  # plain text, tables flattened to lines
vinci.info()  # legal form, registered office, activities, parent, link to the report
vinci.annual_report(2024).open()  # open the report in the browser
```

`eurofin notes vinci "income tax"`, `eurofin info vinci` and `eurofin open vinci` do the same
from the command line ([details](https://github.com/pm-alexandre/eurofin/blob/main/docs/report-text.md)).

Go past the standard line items: every figure a report tags, with its concept, unit, period and
dimensions, as a DataFrame: the company's own extension concepts, equity components, segment
breakdowns where the company tags them.

```python
report = vinci.annual_report(2024)
report.query("revenue", own_year=True)  # every fact whose concept mentions revenue, no comparatives
report.query("lease liabilities", dimensional=False)  # totals only
report.query(dimensional=True)  # breakdowns: segments, equity components...
```

`eurofin facts vinci revenue` does the same from the command line, for listed, Danish and
Finnish companies.

## Into a spreadsheet

- `--copy` puts the table on the clipboard: paste it into Excel, LibreOffice or Google Sheets
  with Ctrl+V, one value per cell.
- `-o file.xlsx` writes an Excel workbook; `-o file.csv` a CSV file.
- `--millions` gives amounts in millions instead of full units (per-share values unchanged).
- Decimal marks follow your system settings: `8,76` with `;` columns on a French, German or
  Spanish computer, `8.76` with `,` elsewhere. Force one with `--decimal ,` or `--decimal .`.

## Command line

```powershell
uv run eurofin help                                          # every command at a glance
uv run eurofin countries                                     # country codes and registry numbers
uv run eurofin find tallink                                  # listed and national registries at once
uv run eurofin show vinci                                    # income statement, last 3 years
uv run eurofin show vinci --statement all -o vinci.xlsx      # all statements to Excel
uv run eurofin show vinci --from 2021 --to 2024 --copy       # copy, then Ctrl+V in a spreadsheet
uv run eurofin show vinci --full                             # every line, as published
uv run eurofin ratios vinci                                  # ratios, with their formulas
uv run eurofin compare vinci bouygues eiffage --metric revenue
uv run eurofin history vinci revenue                         # every year available
uv run eurofin check lvmh                                    # check the published data
uv run eurofin search total                                  # find a company and its LEI
uv run eurofin search MC.PA                                  # or by ticker
uv run eurofin show total --country FR                       # narrow a name to one country
uv run eurofin items                                         # available metrics
```

## MCP server (Claude Desktop)

Add to `claude_desktop_config.json` (use the folder where you cloned eurofin), then restart Claude Desktop:

```json
{
  "mcpServers": {
    "eurofin": {
      "command": "uv",
      "args": ["--directory", "C:\\dev\\eurofin", "run", "eurofin", "mcp"]
    }
  }
}
```

Tools: `search_company`, `get_statement`, `compare_companies`, `get_ratios`, `get_history`,
`list_line_items`, `list_countries` and more ([full list](https://github.com/pm-alexandre/eurofin/blob/main/docs/mcp.md)).

## How numbers are produced

- Only **consolidated** facts (no segment dimension) of each report's own fiscal year are used;
  each year comes from its own annual report, as originally published.
- ~50 line items are mapped to **standard IFRS concepts only** (`eurofin/concepts.py`).
  Company-specific extensions are never mapped silently.
- If a company does not report a concept, the value is `NaN`: never estimated or derived.
- Expenses and cash outflows are shown negative, as in published statements; the raw
  XBRL value and the sign applied are kept in `.details`.
- Only annual reports are used (interim reports are skipped). Years ending in January or
  February (retail, 52/53-week years) are labelled with the previous year.
- Published data is **checked, never corrected**: accounting identities, inverted signs and
  missing years are reported by `financials().check()`, under each table in the CLI, and in
  the MCP `warnings` field.
- Downloaded reports are cached on disk, compressed (about 1 MB each; `EUROFIN_CACHE_DIR` to
  change the location). A company's list of reports is kept 12 hours, so asking again is
  instant; several reports, or several listed groups in `compare`, download side by side.

## Development

```powershell
uv run pytest                       # tests (offline: trimmed real filings + recorded cassettes)
uv run pytest --record-mode=once    # record new cassettes (network)
uv run ruff format . ; uv run ruff check . --fix
uv run mypy
uv run mkdocs serve                 # documentation (docs/)
```

Full documentation: see [`docs/`](https://github.com/pm-alexandre/eurofin/blob/main/docs/index.md).

## Licence

MIT
