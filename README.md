# eurofin

[![CI](https://github.com/pm-alexandre/eurofin/actions/workflows/ci.yml/badge.svg)](https://github.com/pm-alexandre/eurofin/actions/workflows/ci.yml)

**European company financial statements in two lines of Python.**

`eurofin` reads the official ESEF (XBRL) annual reports published on
[filings.xbrl.org](https://filings.xbrl.org) and turns them into clean pandas tables:
income statement, balance sheet and cash flow, with the source XBRL concept kept next to every number.

![eurofin in a terminal: an income statement, a comparison of three companies and a data check](https://raw.githubusercontent.com/pm-alexandre/eurofin/main/docs/assets/demo.gif)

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

## Coverage

Listed groups across the EU, and the accounts of unlisted companies from the national registries
that publish them as data. Every source is free; one needs a free account.

| Companies | Look up by | Accounts | Years | Account needed |
|---|---|---|---|---|
| EU-listed groups (ESEF) | name, ticker, LEI | consolidated IFRS, full statements | 2020 onwards | no |
| France, every company | SIREN or name | statutory (French GAAP); group accounts when filed | 2017 onwards | free INPI account |
| Denmark, every company | `DK:` CVR (name with free CVR access) | statutory or group (Danish GAAP or IFRS) | about 2013 onwards | no |
| Finland | `FI:` Business ID or name | statutory, statements filed digitally | 2021 onwards | no |
| Slovakia, every company | `SK:` IČO | statutory (Slovak GAAP forms) | 2014 onwards | no |
| Latvia, every company | `LV:` registration number or name | statutory or group | 2006 onwards | no |
| Estonia, every company | `EE:` registry code or name | key figures, company or group | 2019 onwards | no |
| United Kingdom, every company | `GB:` company number or name | UK GAAP accounts filed as iXBRL, company or group | 2010s onwards | free Companies House key |
| Romania, every company | `RO:` fiscal code (CUI) | key figures of the company's accounts | 2019 onwards | no |
| Norway, every company | `NO:` organisation number or name | company or group, income statement and balance sheet | last 3 years filed | no |
| Belgium, every company | `BE:` enterprise number or name | statutory (Belgian GAAP), income statement and balance sheet | filed from 2022 | no |
| Luxembourg, every company | `LU:` RCS number or name | statutory (Luxembourg GAAP), income statement and balance sheet | 2012 onwards | no (yearly files of ~250 MB, downloaded once) |

`find_company("name")` searches every source at once; `screen("EE" / "LV" / "RO", "revenue")`
ranks every company of a country. How each registry was chosen, and why some countries are not
covered yet: [other registries](https://github.com/pm-alexandre/eurofin/blob/main/docs/registries.md).

> Status: beta (v0.5). Feedback and issues welcome.

## Installation

```powershell
pip install eurofin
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

## French companies, listed or not

With a free INPI account, eurofin also reads the statutory accounts of any French company,
by SIREN or name ([setup](https://github.com/pm-alexandre/eurofin/blob/main/docs/french-companies.md)):

```python
from eurofin import FrenchCompany

FrenchCompany("552081317").financials(start=2021).income_statement()
```

```powershell
eurofin show 552081317 --copy
eurofin search "boulangerie de la fontaine" --source inpi   # find a SIREN, largest companies first
```

> **Group or company?** A name or ticker gives a listed group's **consolidated** accounts
> (IFRS); a SIREN gives the **statutory** accounts of one French legal entity (French GAAP).
> For a listed group they differ: in 2024 Michelin's parent company (SIREN 855200887) made
> €1.2bn net income, the group €1.9bn. `eurofin compare michelin 855200887 -m net_income`
> shows both rows and warns that they are not like for like.
> Small companies are shown in thousands or euros, large ones in millions.

The group accounts that the parent company of an unlisted French group files are available
too: `FrenchCompany("855200887").financials(consolidated=True)` or `eurofin show 855200887
--consolidated` (fewer items; [caveats](https://github.com/pm-alexandre/eurofin/blob/main/docs/french-companies.md#consolidated-accounts-of-a-group)).

## Danish companies

Danish companies, listed or not, by CVR number, with no account needed: consolidated IFRS
accounts of unlisted groups such as LEGO, Danish GAAP group or company accounts otherwise
([details](https://github.com/pm-alexandre/eurofin/blob/main/docs/danish-companies.md)).
Write `DK:` before the number: 8 digits alone are never guessed to be Danish.

```powershell
eurofin show DK:54562519 -s all      # LEGO A/S
eurofin history DK:38635212 revenue
```

## Finnish companies

Finnish companies by Business ID, with no account needed: the statutory accounts that
companies file digitally with the Finnish Trade Register, mostly small and medium-sized
companies, from 2021
([details](https://github.com/pm-alexandre/eurofin/blob/main/docs/finnish-companies.md)).

```powershell
eurofin search sykli --source fi     # find the Business ID
eurofin show FI:0681365-1 -s all
```

## UK companies

Every UK company by company number or name, from the accounts it files with Companies House
(iXBRL): the balance sheet for nearly every company, the income statement for those that file
one (medium and large companies). Needs a free Companies House API key in `CH_API_KEY`
([details](https://github.com/pm-alexandre/eurofin/blob/main/docs/uk-companies.md)).

```powershell
eurofin search "pendle print" --source gb   # find the company number
eurofin show GB:02897158 -s all
```

## Slovak companies

Slovak companies by IČO, with no account needed: the statutory accounts every company files
with the Register of Financial Statements, from 2014 (companies reporting under IFRS file PDFs
and have no figures)
([details](https://github.com/pm-alexandre/eurofin/blob/main/docs/slovak-companies.md)).

```powershell
eurofin show SK:00681300 -s all
```

## Latvian companies

Latvian companies by registration number or name, with no account needed: the annual reports
the Register of Enterprises publishes as open data, from 2006, company or group accounts
([details](https://github.com/pm-alexandre/eurofin/blob/main/docs/latvian-companies.md)).

```powershell
eurofin search latvenergo --source lv   # find the registration number
eurofin show LV:40003032949 -s all
```

## Estonian companies

Every Estonian company by registry code or name, with no account needed: about 15 key figures
(revenue, staff costs, operating and net profit, assets, equity, liabilities) of each annual
report since 2019, company or group, from the e-Business Register's open data
([details](https://github.com/pm-alexandre/eurofin/blob/main/docs/estonian-companies.md)).

```powershell
eurofin search "tallink grupp" --source ee   # find the registry code
eurofin show EE:10238429 --consolidated
```

## Romanian companies

Every Romanian company by fiscal code (CUI), with no account needed: the key figures of its
annual accounts (turnover, total income and expenses, gross and net profit, assets, debts,
equity, headcount) that the tax administration ANAF publishes, from 2019
([details](https://github.com/pm-alexandre/eurofin/blob/main/docs/romanian-companies.md)).

```powershell
eurofin show RO:160796 -s all   # Automobile Dacia
eurofin screen RO -n 20         # the 20 largest Romanian companies by turnover
```

## Norwegian companies

Every Norwegian company by organisation number or name, with no account needed: the last three
years of its annual accounts (income statement and balance sheet), its own or its group's, from
the Brønnøysund Register of Company Accounts
([details](https://github.com/pm-alexandre/eurofin/blob/main/docs/norwegian-companies.md)).

```powershell
eurofin search "kiwi norge" --source no
eurofin show NO:923609016 --consolidated   # Equinor's group accounts, in dollars
```

## Belgian companies

Every Belgian company by enterprise number or name, with no account needed: its annual accounts
filed with the National Bank of Belgium's Central Balance Sheet Office (income statement and
balance sheet, to the cent), for accounts filed in the structured format since 2022
([details](https://github.com/pm-alexandre/eurofin/blob/main/docs/belgian-companies.md)).
Source: National Bank of Belgium.

```powershell
eurofin search colruyt --source be
eurofin show BE:0403170701 -s all          # Electrabel
```

## Luxembourg companies

Every Luxembourg company by RCS number or name, with no account needed: the balance sheet and
income statement it filed through eCDF, to the cent, from STATEC's open data (CC BY 4.0). The
first look-up downloads the yearly files it needs once (about 250 MB each, kept as 20 MB)
([details](https://github.com/pm-alexandre/eurofin/blob/main/docs/luxembourg-companies.md)).
Source: STATEC – Centrale des bilans.

```powershell
eurofin search "rtl group" --source lu
eurofin show LU:B10807 -s all              # RTL Group S.A., its own accounts
```

## Into a spreadsheet

- `--copy` puts the table on the clipboard: paste it into Excel, LibreOffice or Google Sheets
  with Ctrl+V, one value per cell.
- `-o file.xlsx` writes an Excel workbook; `-o file.csv` a CSV file.
- `--millions` gives amounts in millions instead of full units (per-share values unchanged).
- Decimal marks follow your system settings: `8,76` with `;` columns on a French, German or
  Spanish computer, `8.76` with `,` elsewhere. Force one with `--decimal ,` or `--decimal .`.

## Command line

```powershell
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
`list_line_items`.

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
- Downloaded reports are cached on disk (`EUROFIN_CACHE_DIR` to change the location).

## Development

```powershell
uv run pytest                       # tests (offline: trimmed real filings + recorded cassettes)
uv run pytest --record-mode=once    # record new cassettes (network)
uv run ruff format . ; uv run ruff check . --fix
uv run mypy
uv run mkdocs serve                 # documentation (docs/)
```

Full documentation: see [`docs/`](docs/index.md).

## Licence

MIT
