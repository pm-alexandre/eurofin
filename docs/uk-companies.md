# UK companies (company number)

eurofin reads the **accounts UK companies file with Companies House**, listed or not. Since the
2010s nearly every company files them electronically as iXBRL: an HTML document whose figures
carry XBRL tags. eurofin reads those figures itself.

!!! note "A free API key is needed"
    Companies House serves the documents through its public data API, which needs a key: create
    an account at <https://developer.company-information.service.gov.uk/>, add an application and
    a **REST** key, then set it in the `CH_API_KEY` environment variable. The key is sent to
    Companies House only (never to the storage service the documents come from), and is never
    logged or cached.

!!! note "Always say it is British"
    Like every national number other than a French SIREN, a company number (8 characters:
    `02897158`, `SC123456`) is never guessed: write `GB:` before it, or pass `country="GB"` /
    `--country GB`.

## What is covered

- **The balance sheet, for nearly every company**, in the UK format: fixed assets (tangible,
  intangible), stocks, debtors, cash, current assets, creditors due within one year, net current
  assets, total assets less current liabilities, creditors due after more than one year,
  provisions, net assets, capital and reserves. The UK format has **no total assets** line:
  eurofin does not compute one.
- **The income statement**, when the company filed one: turnover, cost of sales, gross profit,
  distribution costs, administrative expenses, operating profit, profit before tax, tax, profit
  for the year, staff costs. Small companies may file "filleted" or micro-entity accounts with a
  balance sheet only: about 1 filing in 15 includes an income statement.
- Amounts in the accounts' own currency (mostly GBP; some companies report in USD or EUR), in
  full units: `1,234` shown in thousands is `1234000`.
- The company's own accounts by default; **the group's** with `consolidated=True` (or
  `--consolidated`), from the group accounts a parent company files: the group's figures are
  tagged apart (`uk-bus:Consolidated`), the parent's own figures without that tag.

## Python

```python
from eurofin import UKCompany

pendle = UKCompany("02897158")
pendle.financials().balance_sheet()
pendle.financials(start=2020).check()  # PDF-only years, missing income statement...
pendle.facts("net_assets")  # every year filed electronically

UKCompany("01074356").financials(consolidated=True).income_statement()  # a group's accounts
```

## Command line

```powershell
eurofin search "pendle print" --source gb
eurofin show GB:02897158 -s all
eurofin show GB:01074356 --consolidated    # group accounts
eurofin items --source gb                  # items and the FRS 102 concepts behind them
eurofin find "pendle print"                # with the key set, Companies House is searched too
```

## How figures are read

- Each tagged figure is read as displayed, with its format (`1,234.5`, a dash for zero), then
  multiplied by `10^scale` and negated when the tag says `sign="-"`. A figure whose number,
  period or unit cannot be read is skipped, never guessed.
- Concepts are named by taxonomy family, whatever prefix the filing software chose: every FRS
  102 core concept is `uk:<Name>` (`uk:Equity`, `uk:TurnoverRevenue`).
- Creditors are one concept split by a dimension: the statements read
  `uk:Creditors[WithinOneYear]` and `uk:Creditors[AfterOneYear]`. Filers use the maturity axis
  (within / after one year) or the current / non-current axis, which mean the same in the UK
  formats (current creditors equal current assets less net current assets in 1,171 of 1,173
  filings checked); the maturity axis wins when both are tagged. Creditors tagged with no
  dimension may be those due within one year or all of them: they are read as due within one
  year only when the filing's own totals agree (current assets less them equal net current
  assets), and left empty otherwise.
- Expenses and the tax charge are tagged positive in UK filings; they are shown negative, like
  every other source. On every filing with an income statement in a day's bulk file, gross
  profit equals turnover less cost of sales, and profit equals profit before tax less tax.
- Only figures for the accounts' closing date (balance sheet) or the 12 months ending on it
  (income statement) are used. First accounts of a new company covering more than 12 months
  therefore show no income statement.

## Checks

`check()` reports, for each year:

- accounts filed as **PDF only** (no figures);
- accounts **without an income statement**;
- with `consolidated=True`, accounts that are **not group accounts**;
- **capital and reserves different from net assets**, or **net current assets different from
  current assets less creditors due within one year**: usually a minus sign missing from the
  tags. In a day's filings this concerns about 1 filing in 40. Figures are shown as filed.

Data: Companies House, under the Open Government Licence (Crown copyright).
