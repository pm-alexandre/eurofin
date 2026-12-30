# Command line

`pip install eurofin` gives you the `eurofin` command. To run it without installing anything, use
[uv](https://docs.astral.sh/uv/): `uvx eurofin show vinci`. From a clone of the project, after
`uv sync`: `uv run eurofin show vinci`.

## Where to start

```bash
eurofin help                # every command at a glance, grouped by what it is for
eurofin countries           # country codes (ISO 3166-1 alpha-2) and registry number formats
eurofin countries lu        # how to look up a company of one country (code or English name)
eurofin show total --country FR   # narrow a name search to one country
```

Country codes are ISO 3166-1 alpha-2, as on filings.xbrl.org; the EU's `UK` and `EL` are read as
`GB` and `GR`. The same code goes before a registry number: `DK:54562519`, `LU:B10807`.

## Find a company

```bash
eurofin find tallink                   # listed companies and every national registry at once
eurofin find nokia --in listed --in FI # only some sources: listed, FR, DK, FI, LV, EE
```

Each match comes with the id to pass to `eurofin show`: an LEI, a SIREN, or a national number
with its prefix (`FI:0114296-7`, `LV:40003032949`, `EE:10238429`). Denmark is searched when CVR
credentials are set, Estonia once its register has been downloaded (after a first Estonian
search or lookup). Sole traders are never listed.

### By name, in any country

From version 0.8.0, a name works wherever a number does:

```bash
eurofin show vinci                     # listed companies first, then the national registries
eurofin show LV:lidl                   # a country and a name: only that country's registry
eurofin show ES:inditex                # no registry covered there: its listed companies
eurofin show lidl --country LV         # listed companies of the country, then its registry
```

eurofin opens a company only when one clearly bears the name, and says which one it read when
others are close. Otherwise it lists them with the id to pass:

```text
Error: 3 companies match 'rimi'. Use a more precise name or pass the id:
  - SIA "RIMI LATVIA" (id LV:40003053029)
  - SIA "RIMI BALTIC" (id LV:40003592957)
  - RIMI Logistics SIA (id LV:40003275102)
```

| Country | Search by name |
|---|---|
| Belgium, Finland, France, Latvia, Norway, Slovakia | Yes |
| Estonia, Luxembourg | Yes, after a one-time download (about 20 MB and 250 MB). A name without a country searches them only once they are downloaded |
| United Kingdom | With the free `CH_API_KEY` |
| Denmark | With free CVR credentials |
| Romania | No: use the fiscal code (`RO:160796`) |

If filings.xbrl.org does not answer, a name alone opens no unlisted company, because a listed one
could have the same name: the error lists the registries' matches instead.

## Show a company

```bash
eurofin show vinci                          # income statement, last 3 years
eurofin show vinci --statement balance      # income | balance | cash-flow | all
eurofin show eiffage --years 5              # the 5 most recent fiscal years
eurofin show vinci --from 2021 --to 2024    # a range of fiscal years
eurofin show vinci --from 2022              # from 2022 to the latest
eurofin show vinci -s all -o vinci.xlsx     # save the three statements to Excel
eurofin show vinci -o vinci_income.csv      # .csv, .xlsx or .json
eurofin show vinci --full                   # every line as published, with headings and subtotals
eurofin show vinci --full -s all -o vinci.xlsx
eurofin show 552081317                      # a French company by SIREN (INPI account needed)
eurofin show DK:54562519                    # a Danish company by CVR number (or --country DK)
eurofin show FI:0681365-1                   # a Finnish company by Business ID (or --country FI)
eurofin show SK:00681300                    # a Slovak company by IČO (or --country SK)
eurofin show LV:40003032949                 # a Latvian company by registration number (or --country LV)
eurofin show EE:10238429 --consolidated     # an Estonian group by registry code (or --country EE)
eurofin show GB:02897158                    # a UK company by company number (CH_API_KEY needed)
eurofin show RO:160796                      # a Romanian company by fiscal code (CUI)
eurofin show NO:923609016 --consolidated    # a Norwegian group by organisation number
eurofin show BE:0403170701                  # a Belgian company by enterprise number
eurofin show LU:B10807                      # a Luxembourg company by RCS number
```

`--full` shows the statement the way the company published it (its lines, order and signs)
instead of the standard items; see [Full statements](python-api.md#full-statements).

ESEF annual reports exist from fiscal year 2020 (2021 in some countries): earlier years are not
available. Years of a range with no report are listed in the warnings.

## Into a spreadsheet

```bash
eurofin show vinci --copy                   # copy the table, then Ctrl+V in Excel or Google Sheets
eurofin show vinci -s all --copy --millions # the three statements, amounts in millions
eurofin show vinci -o vinci.csv             # CSV that opens cleanly in your Excel
eurofin show vinci -o vinci.xlsx --millions
```

| Option | Effect |
|--------|--------|
| `--copy` | Copy to the clipboard as tab-separated values: one value per cell when pasted |
| `--millions` | Export and copy amounts in millions instead of full units (per-share values unchanged). On screen, amounts are always shown in millions, thousands or units depending on the company's size |
| `--decimal auto` | Default: decimal mark of your system (`,` on a French computer, with `;` columns in CSV files) |
| `--decimal ,` / `--decimal .` | Force the decimal mark |

On Linux, `--copy` needs `xclip` or `xsel`.

## Compare companies

```bash
eurofin compare vinci inditex stellantis --metric revenue
eurofin compare vinci inditex --metric net_income_attributable_to_parent --years 5 -o cmp.xlsx
eurofin compare vinci airbus michelin -m revenue --from 2022 --to 2025 --copy --millions
eurofin compare vinci inditex stellantis -m operating_margin   # ratios too
```

### Growth since a year

From version 0.8.0, `--growth` adds the change between two years, as an amount and in %:

```bash
eurofin compare EE:selver "EE:maxima eesti" "EE:rimi eesti food" -m revenue --from 2019 --growth
eurofin history EE:selver revenue --from 2019 --growth    # every year against 2019
```

Choose the years with `--from` and `--to`; otherwise it runs from the first full year that every
company reports to the last one. The change stays empty when one of the two years is missing, or
when the currency or the length of the fiscal year changed. There is no % from a loss or from
zero, a figure more than 11 times its start is shown as a multiple (`×56`), and ratios give a
difference in points. Amounts are not adjusted for inflation. Files saved
with `-o` have the columns `change` and `change_pct` (0.32 for +32%); a chart is drawn without
them.

## History of one item

```bash
eurofin history vinci revenue               # every annual report available, with its filing
eurofin history vinci net_income --from 2021 -o vinci_net_income.xlsx
eurofin history 552081317 revenue           # a French company: INPI accounts since 2017
eurofin history vinci revenue --copy --millions
```

Each row shows the value, the XBRL concept (or cerfa lines), the period and the filing it comes
from. "—" with "no report" means no annual report for that year; "—" with a filing id means
the report does not contain the item. Exports: `.csv`, `.xlsx` (value and provenance) or
`.json`.

## Charts

From version 0.8.0, give `compare` or `history` an image file and they draw the table (`.png`, `.svg` or `.pdf`):

```bash
pip install "eurofin[charts]"               # once: adds matplotlib
eurofin compare LV:40203023760 LV:40003053029 LV:40003520643 -m net_income --from 2019 -o latvia.png
eurofin history EE:10379733 revenue -o selver.png --title "Selver's sales since 2019"
```

See [Charts in Python](python-api.md#charts) for what is drawn and what is refused.

## Sales by activity or country

For Estonian companies, from their annual reports since 2019 (eurofin 0.8.0 or later):

```bash
eurofin sales EE:10379733                   # what the company sells, by activity
eurofin sales EE:10003666 --by country -o sales.xlsx
```

See [Estonian companies](estonian-companies.md#sales-by-activity-or-country).

## Ratios

```bash
eurofin ratios vinci                        # margins, returns, structure, cash flow, with formulas
eurofin ratios vinci --from 2021 -o vinci_ratios.xlsx   # sheets: ratios, formulas, details
eurofin ratios 552081317                    # a French company (statutory accounts)
```

"—" means an input of the ratio is not reported for that year; see [Ratios](python-api.md#ratios).

## Rank companies

Every company of a country, listed or not, ranked by one figure (Estonia and Latvia):

```bash
eurofin screen EE                                 # largest Estonian companies by revenue
eurofin screen LV -m net_income --ascending       # largest Latvian losses, latest year
eurofin screen EE -m total_assets -y 2024 --consolidated -n 100 -o ee-groups.xlsx
eurofin screen LV -m net_margin --min-revenue 10e6  # ratios too, among companies above EUR 10m
eurofin screen RO --sector 29                     # Romanian car makers and parts (activity code 29)
eurofin screen EE --since 2019 --min-revenue 50e6  # fastest growth since 2019 (0.8.0 or later)
```

See [Ranking companies](screening.md).

## Latest reports

```bash
eurofin latest                        # the 30 reports most recently added, every country
eurofin latest --country FR -n 100    # French ones
eurofin latest -c DK -y 2025 -n 500 -o dk-2025.xlsx   # every Danish report of fiscal 2025
```

## Annual report text

Listed companies only (ESEF reports): the notes to the accounts, the company's details and
its reports.

```bash
eurofin notes vinci                  # list the notes of the latest annual report
eurofin notes vinci "income tax"     # print one note as text
eurofin notes vinci goodwill -y 2024 -o goodwill.txt
eurofin notes asml "Cymer" --in-text # notes whose text mentions a word
eurofin info asml                    # legal form, registered office, activities, parent
eurofin filings vinci                # every report on filings.xbrl.org, with a link
eurofin open vinci --year 2024       # open the annual report in the browser
```

## Every figure of a report

Every fact an XBRL report tags, beyond the ~40 standard items: the company's extension
concepts, equity components, segment breakdowns where tagged. Listed companies (ESEF), Danish
(`DK:`), Finnish (`FI:`) and UK (`GB:`) companies.

```bash
eurofin facts vinci revenue             # facts whose concept contains every word, latest report
eurofin facts vinci "lease liabilities" --kind totals
eurofin facts vinci --kind breakdowns   # dimensional facts only (segments, equity components...)
eurofin facts vinci revenue -y 2024 --comparatives   # with the earlier years the report restates
eurofin facts vinci -o vinci-facts.xlsx # every numeric fact of the report into a spreadsheet
```

Values are as reported, in full units. A figure tagged twice with the same value (statement and
note) is shown once; `--text` adds text facts.

## Other commands

```bash
eurofin check lvmh                  # check the published data (exit code 3 if inconsistent)
eurofin check lvmh --from 2022 --to 2024
eurofin search total                # find companies and their LEI
eurofin search MC.PA                # by ticker (suffix = exchange: PA Paris, AS Amsterdam...)
eurofin search michelin --source inpi   # French companies, largest first, with revenue
eurofin search tallink --source ee      # Estonian companies and their registry code
eurofin search total --country FR
eurofin items                       # list metrics and the IFRS concepts behind them
eurofin items --statement balance
eurofin mcp                         # start the MCP server (see "MCP server")
eurofin --version
eurofin -v show vinci               # with progress logs
```

## Exit codes

| Code | Meaning |
|------|---------|
| 0 | Success |
| 1 | Bad input: unknown company or metric, ambiguous name, unsupported file format |
| 2 | Network error reaching filings.xbrl.org |
| 3 | `eurofin check` found inconsistencies in the published data |
