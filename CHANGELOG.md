# Changelog

All notable changes to this project are documented in this file.
The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/).

## [Unreleased]

## [0.8.0] - 2026-12-29

Any company by name, growth since a year, charts, Estonian sales by activity and country, and a
plugin for Claude Code. eurofin also keeps working from the reports saved on your computer when
filings.xbrl.org is down. The figures already shown do not
change.

### Added

- Any company by name: `eurofin show LV:lidl` searches one country's registry, and a name alone is
  searched among listed companies, then in the national registries. Several matches are listed with
  the id to pass, never guessed. Works in every command that takes a company, in `compare()`, in the
  MCP server and with `open_company()`, now part of the public API. Romania still needs a number.
- Growth since a year, as an amount and in %: `--growth` with `eurofin compare` and
  `eurofin history`, `growth()` in Python, `growth=true` in the MCP server.
- Rank a country's companies by growth: `screen("EE", since=2019)`, `eurofin screen EE --since 2019`,
  or `since` in the MCP server.
- Website: look up and compare the largest Estonian and Latvian companies online, without installing
  anything. The figures are the ones eurofin returns, refreshed every week.
- Slovak companies can be searched by name (register of legal persons, RPO).
- Charts: `chart()` in Python, or `-o file.png` (`.svg`, `.pdf`) with `eurofin compare` and
  `eurofin history`. Needs matplotlib: `pip install "eurofin[charts]"`. The footer says whose
  accounts are shown, a missing year stays empty, and amounts in different currencies are refused.
- Estonian companies: sales by activity or by country, with `EstonianCompany.sales()` and
  `eurofin sales`. Each split says whether it covers the company alone or its group.
- `compare()` also gives the metric and each company's currency, in `table.attrs`.
- A plugin for Claude Code: the MCP server and a skill, installed with two commands.
- Three guides on the website: comparing companies in Excel, reading an ESEF report in Python, and
  Estonian company data in Python.
- The MCP server marks its tools as read-only, so clients can run them without asking each time.
- `SourceUnavailable`, the error raised when filings.xbrl.org does not answer.

### Changed

- When filings.xbrl.org is down, companies already looked up still work, from the reports saved on
  your computer. A warning gives the date of the list used, in Python, the command line and the MCP
  server.
- Downloads from the Estonian register carry on from where they stopped when the server cuts them.
- When nothing is saved, the error comes in under a minute if the server cannot be reached, and says
  what is happening. It is now a `SourceUnavailable` (an `EurofinError`) instead of an `httpx` error.

### Fixed

- Latvian companies: operating, investing and financing cash flows are no longer left out when only
  the exchange-rate line was published with the opposite sign (Lidl Latvija, 2022 to 2024).
- Name searches that differ only by a space or punctuation ("air liquide", "airliquide") no longer
  share the same saved answer. Thanks to @xmacg198620.

## [0.7.1] - 2026-12-28

A website with a home page, a shorter README, and an entry in the official MCP registry. No
change to the figures.

### Added

- A home page for the website: real figures to click through with their source, a time estimate,
  and the countries covered. The previous page is now the quick start.
- Each release also updates eurofin's entry in the official MCP registry, where MCP clients and
  directories look for servers.

### Changed

- Shorter README; the full documentation is now a website, with a page on every country covered.
- Claude Desktop setup no longer needs a clone of the project: `uvx eurofin mcp`.

### Fixed

- The MCP server needs version 2 of the `mcp` package: eurofin now asks for it, so an older one
  already installed is upgraded instead of stopping the server.

## [0.7.0] - 2026-12-17

Faster (reports downloaded side by side, a 12-hour cache of company lookups, a cache ten times
smaller), five new line items for listed groups that fill many empty cells (net financial
result, interest expense, customers and suppliers alone, depreciation with impairment), and
Swedish company names.

### Added

- `financial_result` for listed groups: the net financial result as reported
  (`FinanceIncomeCost`), which many groups show instead of separate finance income and costs.
  Same name as the national registries' line, so `compare(..., "financial_result")` mixes listed
  and unlisted companies. Checked by hand on Ahold Delhaize 2025 (-647), LVMH 2024 (-792),
  Airbus 2025 (+268) and AB InBev 2025 (-4,465).
- `interest_expense` for listed groups (`InterestExpense`), shown negative like other expenses:
  interest alone where a group reports it (Ahold Delhaize 2025: -350, Airbus 2025: -770), or the
  line a company chooses to tag with it (Bouygues' "charges financières", 2024: -391). Never
  mixed with `finance_costs`.
- `current_trade_receivables` and `current_trade_payables` for listed groups: customers and
  suppliers alone (`CurrentTradeReceivables`, `TradeAndOtherCurrentPayablesToTradeSuppliers`),
  next to the existing "trade and other" lines, which many groups do not report (Stellantis
  2025: 5,662 and 29,999). Checked by hand on Novo Nordisk's 2024 and 2025 reports and on
  Stellantis 2025.
- `depreciation_amortisation_impairment` for listed groups: depreciation, amortisation and
  impairment on one line, as many groups report them (Heineken 2025: -2,609, Equinor 2025:
  -12,318), never used for `depreciation_amortisation`, which excludes impairment.

### Fixed

- Swedish names: "Volvo" now finds AB Volvo ("Aktiebolaget Volvo") and "Investor" finds
  Investor AB ("Investor Aktiebolag"); Swedish legal forms are set aside when a name matches
  several companies, as for "Enel" or "Ferrari". Volvo Cars stays "Volvo Car", and "Ericsson"
  still lists both companies of that name.

### Changed

- Faster downloads of listed companies' reports: the reports a request needs are downloaded up
  to four at a time, and `compare` loads up to four listed groups side by side (national
  registries stay one at a time). Vinci's last three years from an empty cache: 207 s before,
  64 s now; four groups over three years compared in about 5 minutes, then 0.8 s the second
  time. Calls to filings.xbrl.org stay spaced, across threads too.
- Company searches and each company's list of reports are cached for 12 hours, so asking again
  about a company needs no API call. A report filed in the meantime appears once that time has
  passed.
- The cache is compressed (gzip): a 7 MB report takes about 0.7 MB on disk. Caches written by
  0.6 are still read, and compressed on first use.

## [0.6.1] - 2026-12-17

### Added

- Tour notebook (`notebooks/eurofin_tour.ipynb`), runnable on Google Colab: statements,
  provenance, ratios, comparisons with a chart, data checks, unlisted companies, search and
  country rankings, report text and exports. `scripts/make_tour_notebook.py` regenerates it.

### Fixed

- `capex_ppe` (purchase of property, plant and equipment) was empty for every listed group: it
  was mapped to an IFRS element that does not exist. It now reads
  `PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities`, so `free_cash_flow`,
  `free_cash_flow_margin` and `capex_to_revenue` are filled where a group reports both its
  property, plant and equipment and its intangible assets purchases. Checked by hand on the 2025
  reports of Novo Nordisk, Philips and Ahold Delhaize.

## [0.6.0] - 2026-12-16

Unlisted companies from 11 national registries (France's group accounts, Denmark, Finland,
Slovakia, Latvia, Estonia, the United Kingdom, Romania, Norway, Belgium, Luxembourg), one
search across every source, country rankings, raw XBRL facts, the text of annual reports, and
`eurofin help` / `eurofin countries`.

### Added
- `eurofin help`: every command at a glance, grouped by what it is for.
- `eurofin countries [CODE]`, `countries()` and the MCP tool `list_countries`: the country codes
  (ISO 3166-1 alpha-2), whether each country's listed groups are covered, how to write a
  registry number for its other companies, and why a country's companies are not covered.
  `UK` and `EL` (the EU's abbreviations) are accepted for `GB` and `GR` in `country=`,
  `--country` and as a prefix (`UK:02897158`).
- README: a shorter storefront (why eurofin, one table of every country with a command to try)
  and a second demo GIF for unlisted companies (`docs/assets/registries.gif`);
  `scripts/make_demo_gif.py --set registries` re-records it from the real CLI output.
- Luxembourg companies: `LuxembourgCompany("B10807")`, `eurofin show LU:B10807` (or
  `--country LU`), `eurofin search NAME --source lu`, MCP source `lu`, `find_company` (once a
  yearly file is cached): the balance sheet and income statement every company files through
  eCDF, from STATEC's open data (CC BY 4.0, no account), line by line of the eCDF forms, to the
  cent, charges negative as filed. The yearly files (about 250 MB) are downloaded once and kept
  as about 20 MB of figures. Filings cancelled by a correction are dropped; a year whose own
  accounts were not read is filled from the next accounts' previous-year column, as `check()`
  says. Sole traders (RCS numbers starting with A) are refused. Source: STATEC – Centrale des
  bilans.
- Belgian companies: `BelgianCompany("0403170701")`, `eurofin show BE:0403170701` (or
  `--country BE`), `eurofin search NAME --source be`, MCP source `be`, `find_company`: the
  annual accounts filed with the National Bank of Belgium's Central Balance Sheet Office (no
  account or key), read by heading code of the Belgian standard format (full, abbreviated and
  micro models), to the cent: income statement from turnover or gross margin to profit for the
  period, balance sheet from fixed assets to equity, provisions and amounts payable. Filings in
  the structured format from 2022; years filed as PDF only are listed by `check()`. Group
  accounts are PDF only. Enterprise numbers are checked with their modulus-97 digits. A charge
  filed with the wrong sign is left empty and reported by `check()`. Source: National Bank of
  Belgium.
- Norwegian companies: `NorwegianCompany("923609016")`, `eurofin show NO:923609016` (or
  `--country NO`), `eurofin search NAME --source no`, MCP source `no`, `find_company`: the last
  three years of every company's annual accounts published by the Brønnøysund Register of
  Company Accounts (no account or key): income statement from operating revenue to profit for
  the year, balance sheet from fixed and current assets to equity and debt, the company's own
  or with `consolidated=True` a parent company's group accounts, in the accounts' currency.
  Organisation numbers are checked with their check digit. An expense filed with the wrong
  sign (its subtotal only adds up reversed) is left empty and reported by `check()`.
- UK companies: `UKCompany("02897158")`, `eurofin show GB:02897158` (or `--country GB`),
  `eurofin search NAME --source gb`, from the accounts filed with Companies House as iXBRL (free
  API key in `CH_API_KEY`): the UK balance sheet (fixed and current assets, creditors within and
  after one year, net current assets, net assets, equity) for nearly every company, and the
  income statement (turnover to profit for the year) when the company filed one. Amounts in the
  accounts' own currency; `check()` flags PDF-only years, accounts without an income statement,
  and tagged figures that contradict each other (a missing minus sign). Group accounts with
  `consolidated=True` / `--consolidated`. `find_company` searches Companies House when the key
  is set.
- An iXBRL reader (`eurofin.sources.ixbrl`), validated on a day of UK filings (12,300 accounts).
- `check()` compares a listed company's basic EPS with its net income (group share) divided by
  the weighted average number of shares, and reports a mismatch of a factor of 2 or more: one of
  the three published figures is mis-scaled (Renault Group's 2021 report tags an EPS of 326 for
  3.26 euros; several reports tag the share count in thousands).
- Listed companies by their usual name: `Company("Inditex")` finds "INDUSTRIA DE DISEÑO TEXTIL,
  S.A." When no registered name on filings.xbrl.org matches, the companies Wikidata knows
  under that name (or an alias) are tried by their LEI.
- `screen("RO", ..., sector="29")`, `eurofin screen RO --sector 29`, MCP `screen_companies`
  `sector`: rank Romanian companies of one activity (CAEN / NACE code prefix, as filed with each
  year's accounts).
- Romanian companies: `RomanianCompany("160796")`, `eurofin show RO:160796` (or `--country
  RO`), MCP source `ro`: the key figures of every Romanian company's annual accounts published
  by the tax administration ANAF (no account or key), fiscal years from 2019, in lei: net
  turnover, total income and expenses, gross and net profit or loss; fixed and current assets,
  stocks, receivables, cash, prepaid expenses, total assets, debts, deferred income, provisions,
  subscribed capital and equity; `employees()` gives the average headcount. Fiscal codes are
  checked with their check digit. `screen("RO", ...)` / `eurofin screen RO` ranks every Romanian
  company (about 970,000 a year) from ANAF's yearly files on data.gov.ro.
- `Filing.query(search, dimensional=, own_year=, text=)`, `eurofin facts COMPANY [WORDS]` and the
  MCP tool `query_facts`: every fact of an XBRL report (listed, Danish, Finnish companies) as a
  table with concept, value, unit, decimals, period and dimensions, filtered by words of the
  concept name, totals or breakdowns, own year or comparatives. Reaches what the statements
  leave out: extension concepts, equity components, segment breakdowns.
- `find_company(name)`, `eurofin find NAME` and the MCP tool `find_company`: one search across
  listed companies and the national registries (France, Finland, Latvia; Denmark with CVR
  credentials; Estonia once its register is cached), each match with the id to open it. A
  registry that is down is reported without hiding the others' matches.

- `screen()` ranks on ratios too (`net_margin`, `return_on_equity`, `equity_ratio`...), with the
  formulas of `fin.ratios()`, and keeps only companies above a revenue with `min_revenue=`
  (`eurofin screen EE -m net_margin --min-revenue 10e6`; MCP `screen_companies`).
- `screen(country, metric, year=, top=, consolidated=, ascending=)`, `eurofin screen` and the
  MCP tool `screen_companies`: every Estonian or Latvian company, listed or not, ranked by one
  figure of one fiscal year (revenue, net income, total assets...), with its id to open it. Each
  value is the one the company's own `financials()` gives: same report, same element, same sign.
- Estonian companies: `EstonianCompany("10238429")`, `eurofin show EE:10238429` (or
  `--country EE`), `eurofin search NAME --source ee`, from the key figures the e-Business
  Register publishes as open data for every annual report since 2019 (CC BY 4.0, no account):
  revenue, staff costs, depreciation, operating profit, profit before tax, net profit, assets,
  cash, equity and liabilities, for the company or, with `consolidated=True`, the group. IFRS
  filers file PDFs: only their revenue and total assets are given, and `check()` says so. The
  bulk files (about 25 MB a year) are downloaded once, reduced and cached, then refreshed
  monthly.
- `latest_filings(country, year=, limit=)`: the reports most recently added to filings.xbrl.org
  (company, LEI, closing date, date added, validation errors, link), newest first, by country
  and fiscal year. CLI: `eurofin latest -c FR -y 2025 -n 100 -o file.xlsx`. MCP:
  `latest_filings`.
- Annual report text for listed companies: `Company.notes(year)` gives the notes to the
  accounts as tagged in the ESEF report (`Notes`: search by title or text, `notes["income
  tax"].text`, `.to_df()`); `Company.info()` the legal form, registered office, activities and
  parent the report states; `Company.annual_report(year)` the report, with `Filing.open()`,
  `Filing.notes()`, `Filing.entity_info()` and `Filing.package_link`. CLI: `eurofin notes`,
  `eurofin info`, `eurofin filings`, `eurofin open`. MCP: `get_report_notes`,
  `get_company_info`.
- The CLI no longer crashes on a character the console's code page cannot show.
- Latvian companies: `LatvianCompany("40003032949")`, `eurofin show LV:40003032949` (or
  `--country LV`), `eurofin search NAME --source lv`, from the annual reports the Register of
  Enterprises publishes as open data (CC0, no account): balance sheet, income statement and
  cash flow totals since 2006, the company's own accounts or, with `consolidated=True`, the
  group's. Each value keeps its data column, rounding and currency. Cash flow totals that do
  not add up to the change in cash are left out, and gaps between net income and profit before
  tax less taxes are flagged by `check()`. `--consolidated` (CLI) and `consolidated` (MCP) give a
  Latvian group's accounts.
- French consolidated accounts (INPI type "K"): `FrenchCompany.financials(consolidated=True)`,
  `facts(..., consolidated=True)`, `compare(..., consolidated=True)`, `--consolidated` in the CLI
  and `consolidated` in the MCP tools. This gives the group figures of unlisted French groups.
  Items: revenue, operating income, financial items, net income with its group and minority
  shares, goodwill, balance sheet totals. Equity and income tax are left out because INPI keys
  them in two incompatible ways. `check()` flags years whose figures differ from the prior-year
  comparative of the next accounts (restatements or keying errors), or repeat the previous
  year's figures exactly.
- Slovak companies: `SlovakCompany("00681300")`, `eurofin show SK:00681300` (or `--country SK`),
  from the Register of Financial Statements' open API (CC0, no account): the statutory Slovak
  GAAP accounts every company files, from 2014 (standard and micro-entity forms), with the form
  rows behind each value. Companies reporting under IFRS file PDFs only: `check()` says so.
- Jupyter display: statements, `Ratios` and `Financials` render as readable tables (labels,
  totals in bold, negative amounts highlighted, the accounts shown and the `check()` notes);
  hovering a value shows its XBRL concept, period, unit, decimals, and the reported value when
  its sign was flipped. Printed statements pick millions, thousands or units like the CLI, so
  small companies no longer show rows of 0 and 1. `Statement.labels()` gives each item's label.
- Long history of one line item: `Company.facts(metric)` and `FrenchCompany.facts(metric)`
  read every annual report available (not only the last 3 years) and return a DataFrame
  indexed by fiscal year with the value and its provenance (unit, concept, period, filing id).
  Years without a report, or whose report lacks the item, are `NaN`, never filled in.
  `Financials.history(metric)` does the same over the years of a `Financials`.
- `eurofin history COMPANY METRIC` command (`--from`, `--to`, `-o`, `--copy`, `--millions`).
- MCP tool `get_history`.
- Danish companies: `DanishCompany("54562519")`, `eurofin show DK:54562519` (or
  `--country DK`), from the reports filed with the Danish Business Authority, no account
  needed: consolidated IFRS accounts of groups filing an ESEF instance (unlisted ones such as
  LEGO included), consolidated Danish GAAP accounts, or the company's own accounts, picked
  from the latest report or with `financials(accounts=...)`; `Financials.basis` says which.
  Danish GAAP cash flow statements too (operating, investing, financing, capex, dividends).
  `eurofin search NAME --source dk` and MCP `search_company(source="dk")` find CVR numbers
  by name, with free CVR register credentials (`CVR_USERNAME` / `CVR_PASSWORD`).
  A national number needs its country (`DK:` prefix or
  `country="DK"`); a bare 9/14-digit number stays a SIREN/SIRET. `eurofin items --source dk`,
  MCP `get_statement` with `"DK:<CVR>"` and `list_line_items(source="dk")`.
- Finnish companies: `FinnishCompany("0681365-1")`, `eurofin show FI:0681365-1` (or
  `--country FI`), from the statements filed digitally with the Finnish Trade Register (PRH
  open data, no account needed): statutory income statement and balance sheet from 2021.
  Each statement's sign convention (expenses negative or positive) is read from its own
  subtotals; expenses are always shown negative. `eurofin search NAME --source fi` and MCP
  `search_company(source="fi")` find Business IDs by name (YTJ, no account).

### Changed
- Latvian name search leaves out sole traders (individual merchants and individual
  enterprises), like the Estonian one.

### Fixed
- A name that is one company's registered name without its legal form now finds it:
  `Company("Enel")` is "ENEL - SPA" (not also "Genel Energy"), `"Eni"`, `"Ferrari"`,
  `"Banco Santander"`, `"Sonae"` likewise. Names shared by several companies still list them.
- Listed companies: a report of another company listed under the company's LEI on
  filings.xbrl.org is no longer used. Romgaz's 2021 year showed PREFAB SA's figures (equity
  221 million lei instead of 8,981 million); when another version of the same closing date names
  the company, that one is taken (a different name alone never discards a report: "Grupo
  Inditex" files for Industria de Diseño Textil).
- `compare()` warns about mixed group and single-company accounts without calling every
  registry's accounts French.
- `check()` no longer reports a nil revenue or total (a dormant company) as a sign error; only
  a negative one.
- `eurofin history` no longer fails when the output is not UTF-8 (redirected on Windows).

## [0.5.0] - 2026-12-13

### Added
- Ratios: `Financials.ratios()` (margins, return on equity and assets, effective tax rate,
  current ratio, equity ratio, liabilities to equity, interest cover, asset turnover, free cash
  flow, free cash flow margin, capex to revenue), each a fixed formula over the normalised
  statements, `NaN` when an input is not reported. `.formulas` and `.details` show how every
  value is computed. French statutory accounts get the ratios that apply to them.
- `eurofin ratios`, ratios as `compare()` / `eurofin compare -m` metrics, `get_ratios` in the
  MCP server, and ratios in `eurofin items` / `list_line_items`.

## [0.4.0] - 2026-12-13

### Added
- Full statements: `income_statement(full=True)`, `balance_sheet(full=True)`,
  `cash_flow(full=True)` return every line of the published statement (company lines, order,
  headings, subtotals and presentation signs), with an `outline` (concept, depth, heading) and
  the raw XBRL value and sign of every value in `details`. Also `Financials.to_excel(full=True)`,
  `eurofin show --full` and `get_statement(full=true)` in the MCP server. Listed companies only.
- Only the presentation and label files of a report package are downloaded (HTTP range
  requests), not the whole package; IFRS taxonomy labels are cached per version.

### Changed
- Lines not in a currency (per share amounts, share counts) are never scaled to millions,
  whatever their name.
- Build backend bound widened to `uv_build<0.14` (uv 0.13).

## [0.3.1] - 2026-12-13

### Fixed
- `compare()` dropped a row when a listed group and its parent company (by SIREN) share
  the same name; both rows are kept, labelled consolidated / statutory.
- Small companies were shown in millions (rows of 0 and 1): the CLI now picks millions,
  thousands or units from the company's size, and never prints "-0".
- `--statement all` on French accounts printed an empty cash flow table and a pandas
  `FutureWarning`; it now says that French statutory accounts have no cash flow statement.

### Added
- `compare()` records whether each row is consolidated (listed group) or statutory (French
  entity) in `table.attrs["accounts"]`; `eurofin compare` and the MCP tool warn when a
  comparison mixes both.
- README: when to use a name/ticker (group accounts) or a SIREN (one French entity).

## [0.3.0] - 2026-12-13

Search by ticker; better French name search.

### Added
- Find listed companies by stock ticker: `Company("MC.PA")`, `Company("DG")`,
  `eurofin show MC.PA`, `eurofin search MC`. A Yahoo-style suffix picks the exchange; tickers
  come from Wikidata and are cached for 30 days.
- US companies (e.g. `nvda`) get a clear message pointing to EdgarTools instead of a bare
  "not found".
- French name search ranks large companies by revenue (`michelin` gives the Michelin group
  first) and shows their latest revenue; sole traders are left out.

### Changed
- `AmbiguousCompany` messages list at most 10 companies.
- Tests never touch the user's real cache.

## [0.2.0] - 2026-12-13

French companies, listed or not, from INPI.

### Added
- French companies, listed or not: `FrenchCompany(siren_or_name)` reads the statutory annual
  accounts keyed in by INPI (complete and simplified French GAAP accounts), with ~20 line items
  mapped to their cerfa lines. Credentials come from `INPI_USERNAME` / `INPI_PASSWORD`.
- `--source esef|inpi|auto` in `show`, `check`, `compare`, `search` and `items`; a SIREN uses
  INPI automatically. MCP tools accept SIRENs and a `source` argument.
- `check()` explains confidential accounts, accounts INPI did not key in, and fiscal years that
  are not 12 months long.
- Name search for French companies via the public "API Recherche d'entreprises".
- `compare()` and `eurofin compare` mix listed and French companies (shared metrics such as
  `revenue`, `net_income`, `total_assets`).

### Changed
- `CompanyNotFound` and `AmbiguousCompany` name the identifier they list (LEI or SIREN).

## [0.1.0] - 2026-12-12

First public release.

### Added
- Choose fiscal years: `financials(start=2021, end=2024)`, `--from`/`--to` in the CLI,
  `start_year`/`end_year` in the MCP tools. Requested years without a report are reported.
- Spreadsheet-friendly exports: `--copy` / `Statement.to_clipboard()` (paste into Excel or
  Google Sheets), `--millions` / `millions=True`, and decimal marks that follow the system
  settings (`--decimal`), so CSV files open cleanly in French, German or Spanish Excel.
- Demo GIF in the README and docs, rendered from the real CLI output by
  `scripts/make_demo_gif.py`.
- Consistency checks (`Financials.check()`, `eurofin check`, MCP `warnings`): accounting
  identities, inverted signs, missing years, mixed currencies. Published values are never altered.
- Line items `net_income_continuing` and `operating_cash_flow_continuing`.
- `scripts/validate.py`: validation report on a panel of ~35 large European companies.
- Clearer error when filings.xbrl.org has no data for a company (e.g. German groups).
- `eurofin` command line (Typer + Rich): `show`, `compare`, `search`, `items`, `mcp`, `--version`;
  exports to CSV, Excel and JSON; clear errors and exit codes.
- MCP server (official MCP Python SDK 2.x, `MCPServer`) with tools `search_company`,
  `get_statement`, `compare_companies`, `list_line_items`.
- `eurofin.compare()` and `Financials.to_excel()` (three statements in one workbook).
- Documentation site (MkDocs Material) in `docs/`.
- GitHub Actions CI: ruff, mypy and offline tests on Python 3.10–3.13 (Linux) and 3.12 (Windows).
- Public API: `Company`, `Financials`, `Filing`, `Fact`, `Statement`.
- `Company(name_or_lei, country=None)`: case-insensitive name search, LEI lookup,
  helpful `CompanyNotFound` / `AmbiguousCompany` errors.
- `income_statement()`, `balance_sheet()`, `cash_flow()` with ~50 IFRS line items
  (`eurofin.concepts`), explicit sign conventions and full provenance in `Statement.details`.
- Exports: `to_df()`, `to_csv()`, `to_excel()` (statement + details sheets), `to_json()`.
- On-disk cache of downloaded filings; polite rate limiting and retries on transient errors.
- Offline tests on trimmed real filings (Vinci, Bouygues, Eiffage) and VCR cassettes.
- Project skeleton: uv, `src/` layout, ruff, mypy, pytest, MIT licence.
- Minimal filings.xbrl.org client (`eurofin.sources.xbrl_filings`): entity search,
  filing list, xBRL-JSON download, consolidated fact lookup.
- Prototype notebook: Vinci revenue and net income over 3 fiscal years.

### Fixed (during development)
- CSV exports no longer write `.0` on whole numbers, and are UTF-8 with BOM so Excel
  shows accented company names correctly.
- Company search ignores accents and typographic apostrophes: `Company("L’Oréal")` finds
  L'OREAL, and `Company("Industria de Diseno Textil")` finds Inditex.
- Interim (quarterly, half-year) reports were treated as annual reports: only reports covering
  a full year are now used (`Company.annual_filings()`).
- Fiscal years ending in January or February (52/53-week years, retail years) are labelled with
  the previous year, so a company never gets two columns for the same year.
- Reports that filings.xbrl.org dates on their publication day (Unilever) are matched to the
  fiscal year they actually cover, instead of being dropped.
- Rate limiting: the client honours `Retry-After` and backs off harder on HTTP 429.

[Unreleased]: https://github.com/pm-alexandre/eurofin/compare/v0.8.0...HEAD
[0.8.0]: https://github.com/pm-alexandre/eurofin/compare/v0.7.1...v0.8.0
[0.7.1]: https://github.com/pm-alexandre/eurofin/compare/v0.7.0...v0.7.1
[0.7.0]: https://github.com/pm-alexandre/eurofin/compare/v0.6.1...v0.7.0
[0.6.1]: https://github.com/pm-alexandre/eurofin/compare/v0.6.0...v0.6.1
[0.6.0]: https://github.com/pm-alexandre/eurofin/compare/v0.5.0...v0.6.0
[0.5.0]: https://github.com/pm-alexandre/eurofin/compare/v0.4.0...v0.5.0
[0.4.0]: https://github.com/pm-alexandre/eurofin/compare/v0.3.1...v0.4.0
[0.3.1]: https://github.com/pm-alexandre/eurofin/compare/v0.3.0...v0.3.1
[0.3.0]: https://github.com/pm-alexandre/eurofin/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/pm-alexandre/eurofin/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/pm-alexandre/eurofin/releases/tag/v0.1.0
