# Python API

## Find a company

```python
from eurofin import Company

vinci = Company("Vinci")  # part of the name; case and accents are ignored
loreal = Company("L'Oréal")  # finds "L'OREAL"
vinci = Company("213800WFQ334R8UXUG83")  # or its LEI
lvmh = Company("MC.PA")  # or its ticker; the suffix picks the exchange (PA, AS, MI, MC, DE...)
vinci = Company("DG")  # a ticker in capitals is tried before names
inditex = Company("Inditex")  # the usual name, when the registered one differs
eiffage = Company("Eiffage", country="FR")  # narrow by filing country
```

Country codes are ISO 3166-1 alpha-2 (`"UK"` and `"EL"` are read as `"GB"` and `"GR"`).
`countries()` lists every country eurofin knows, with whether its listed groups are covered
and how to write a registry number for its other companies:

```python
from eurofin import countries

countries()  # indexed by code: country, listed, registry, registry_number, registry_example, note
countries().loc["LU", "registry_example"]  # 'LU:B10807'
```

If several companies match, `AmbiguousCompany` lists them with their LEI (a company whose
ticker matches comes first). Tickers come from Wikidata and are cached for 30 days. A US
ticker such as `NVDA` gives an error pointing to
[EdgarTools](https://github.com/dgunning/edgartools), which covers US companies.
filings.xbrl.org only knows registered names ("INDUSTRIA DE DISEÑO TEXTIL, S.A."): when a
name matches none of them, the companies Wikidata knows under that name ("Inditex") are
tried, by their LEI. If none matches, `CompanyNotFound` suggests close names.

From version 0.8.0, `open_company` opens any company, listed or not, by name or number:

```python
from eurofin import open_company

open_company("LV:lidl")  # a country and a name: that country's registry
open_company("Vinci")  # listed companies first, then the national registries
```

It never guesses: when several companies match, `AmbiguousCompany` lists them, with their ids in
`error.matches`. [How each country is searched](cli.md#by-name-in-any-country).

## Statements

```python
fin = vinci.financials(years=3)  # the last 3 annual reports
fin = vinci.financials(start=2021, end=2024)  # fiscal years 2021 to 2024
fin = vinci.financials(start=2022)  # from 2022 to the latest

income = fin.income_statement()
balance = fin.balance_sheet()
cash = fin.cash_flow()

income.to_df()  # DataFrame: rows = line items, columns = fiscal years, full currency units
income.currencies  # ['EUR']
income.details  # one row per value: concept, raw XBRL value, sign, unit, decimals, period, filing id
```

Printing a statement shows amounts in millions, thousands or units, whichever keeps them
readable (a small company does not show rows of 0 and 1); `to_df()` and every export use full
units.

In a Jupyter notebook, a statement, `fin.ratios()` or `fin` itself displays as a table with
readable labels, totals in bold and negative amounts highlighted. Hover a value to see where it
comes from: its XBRL concept, period, unit and decimals, and the value as reported when its
sign was flipped. `fin` shows the three statements, which accounts they are and the notes of
`fin.check()`.

Line items without a reported value are dropped from the table; pass `include_empty=True`
to keep them as `NaN`.

## Full statements

The statements above are normalised: the same items for every company, so that they can be
compared. To see a statement the way the company published it, pass `full=True`:

```python
income = fin.income_statement(full=True)
income.to_df()  # every line of the published statement, in the company's order
income.outline  # per line: XBRL concept, depth, and whether it is a heading
income.details  # per value: raw XBRL value, sign applied, unit, decimals, period, filing id
fin.to_excel("vinci.xlsx", full=True)  # the three full statements in one workbook
```

- Lines, order, headings and subtotals come from the presentation of the most recent report
  (its XBRL presentation linkbase). Each year's values come from that year's own report.
- Signs follow the report: a line the company shows in brackets (an expense, a tax) is
  negative. The value as tagged in XBRL is kept in `details["xbrl_value"]`, with the `sign`
  applied.
- Labels are the company's English labels when it publishes them, else the official IFRS
  taxonomy labels. Company-specific lines (extension concepts) are included, under the
  company's label.
- Lines with no value in any year are dropped (`include_empty=True` keeps them).
- Listed companies only (ESEF reports); French statutory accounts raise an error. The first
  call reads two small files of the report package (about 300 KB) and the IFRS labels
  (about 3.5 MB, once per taxonomy version); both are cached.

## Exports

```python
income.to_csv("vinci_income.csv")
income.to_csv("vinci_fr.csv", decimal=",", millions=True)  # ";" columns, "8,76": French Excel
income.to_clipboard(millions=True, decimal=",")  # then Ctrl+V in a spreadsheet
income.to_df(millions=True)  # amounts in millions, per-share values unchanged
income.to_excel("vinci_income.xlsx")  # sheets "statement" and "details"
income.to_json("vinci_income.json")  # also returns the JSON text
fin.to_excel("vinci.xlsx")  # the three statements + details in one workbook
fin.to_excel("vinci_m.xlsx", millions=True)
```

## Check the published data

```python
for issue in Company("LVMH").financials(years=2).check():
    print(issue)
# 2023: net income = group share + non-controlling interests is off by ... ;
# the sign of net_income_attributable_to_nci (-778,000,000) looks inverted
```

`check()` returns a list of `Issue` (fiscal year, check, message); it is empty when the data
is consistent. Values are never corrected: see [Data rules](data.md#consistency-checks).

## Compare companies

```python
from eurofin import compare

compare(["Vinci", "Inditex", "Stellantis"], "revenue", years=3)
compare(["Vinci", "Airbus"], "net_income", start=2022, end=2024)
```

Returns one row per company and one column per fiscal year. The metric can be a line item or
a [ratio](#ratios). Run `eurofin items` to list the available metrics.

### Growth since a year

From version 0.8.0, `growth()` reads what `compare()`, `history()` and `facts()` return:

```python
from eurofin import compare, growth

table = compare(["EE:10379733", "EE:10054238"], "revenue", start=2019)
growth(table, start=2019)  # start_year, end_year, change, change_pct (0.32 for +32%)
```

A value is `NaN` when a year is missing, when the currency or the length of the fiscal year
changed, and, for `change_pct`, when the starting figure is zero or negative.

## Long history of one item

`financials()` returns 3 years by default; `facts()` returns one line item over **every**
annual report available, with the provenance of each value:

```python
vinci = Company("Vinci")
history = vinci.facts("revenue")  # all ESEF reports (fiscal 2020 at best)
history = vinci.facts("net_income", start=2021, end=2024)
history["value"]  # pandas Series indexed by fiscal year, full currency units

FrenchCompany("552081317").facts("revenue")  # INPI accounts since 2017
```

The result is a DataFrame indexed by `fiscal_year` with the columns `value`, `unit`,
`concept` (XBRL concept, or cerfa lines for French accounts), `period_start`, `period_end` and
`filing_id`. Each year comes from its own report, as published. A year without a report has
`value` `NaN` and `filing_id` `None`; a year whose report does not contain the item has `NaN`
with the report's `filing_id`. Nothing is filled in or interpolated. `history.attrs` holds the
company, metric, label and kind of accounts. Ratios are not supported: use
`financials(start=...).ratios()`.

## Charts

From version 0.8.0, `chart()` draws what `compare()`, `history()` and `facts()` return. It needs matplotlib:
`pip install "eurofin[charts]"`.

```python
from eurofin import chart, compare

table = compare(["LV:40203023760", "LV:40003053029", "LV:40003520643"], "net_income", start=2019)
chart(table, "latvia.png", title="Lidl has not made a yearly profit in Latvia yet")
```

![Net income of Lidl, Rimi and Maxima in Latvia, 2019 to 2025, drawn by eurofin](assets/chart.png)

One company gives columns, several companies give lines, and several companies over one year give
a ranking. The result is a matplotlib `Figure`, to adjust or save yourself.

- The footer says whether the accounts are those of a group or of one company, and that revenue
  is sales, not profit.
- A year without a figure stays empty, and axes always include zero.
- Amounts in different currencies are refused, because nothing is converted: chart a ratio such as
  `net_margin` instead. Eight companies at most.

## Search, rankings and latest reports

```python
from eurofin import find_company, latest_filings, screen

find_company("tallink")  # listed (LEI) and national registries (SIREN, FI:, LV:, EE:...), with ids
latest_filings("FR", limit=20)  # company, LEI, closing date, date added, link
latest_filings("DK", year=2025, limit=500)  # every Danish report of fiscal 2025
screen("EE", "net_margin", min_revenue=10e6)  # see "Ranking companies"
```

## Ratios

```python
ratios = fin.ratios()
ratios.to_df()  # rows = ratios, columns = fiscal years; percentages as fractions (0.12 = 12 %)
ratios.formulas  # how each ratio is computed
ratios.details  # the input values of every ratio and year
ratios.to_excel("vinci_ratios.xlsx")  # sheets: ratios, formulas, details

compare(["Vinci", "Inditex", "Stellantis"], "operating_margin")  # ratios compare like line items
```

Every ratio is a fixed formula over the normalised statements, with their signs (expenses and
cash outflows negative). Balance-sheet amounts are closing values of the same year. A ratio is
`NaN` when an input is not reported or its denominator is zero: it is never computed from a
substitute line. Net debt and gearing are not provided: companies split their borrowings in
too many ways for a sum of standard lines to be reliable.

| Ratio | Label | Formula | Unit | Accounts |
|---|---|---|---|---|
| `gross_margin` | Gross margin | `gross_profit / revenue` | percent | consolidated |
| `operating_margin` | Operating margin | `operating_income / revenue` | percent | consolidated, statutory |
| `net_margin` | Net margin | `net_income / revenue` | percent | consolidated, statutory |
| `return_on_equity` | Return on equity (group share) | `net_income_attributable_to_parent / equity_attributable_to_parent` | percent | consolidated |
| `return_on_equity` | Return on equity | `net_income / total_equity` | percent | statutory |
| `return_on_assets` | Return on assets | `net_income / total_assets` | percent | consolidated, statutory |
| `effective_tax_rate` | Effective tax rate | `-income_tax / profit_before_tax` | percent | consolidated |
| `current_ratio` | Current ratio | `current_assets / current_liabilities` | times | consolidated |
| `equity_ratio` | Equity ratio | `total_equity / total_assets` | percent | consolidated, statutory |
| `liabilities_to_equity` | Liabilities to equity | `total_liabilities / total_equity` | times | consolidated |
| `interest_cover` | Interest cover | `operating_income / -finance_costs` | times | consolidated |
| `asset_turnover` | Asset turnover | `revenue / total_assets` | times | consolidated, statutory |
| `free_cash_flow` | Free cash flow | `operating_cash_flow + capex_ppe + capex_intangibles` | amount | consolidated |
| `free_cash_flow_margin` | Free cash flow margin | `(operating_cash_flow + capex_ppe + capex_intangibles) / revenue` | percent | consolidated |
| `capex_to_revenue` | Capital expenditure to revenue | `-(capex_ppe + capex_intangibles) / revenue` | percent | consolidated |

"consolidated" ratios apply to listed groups (IFRS), "statutory" ones to French companies
(INPI); return on equity uses the group share for groups and total equity for a single entity.

## Filings and raw facts

```python
vinci.filings()  # every report, interim ones included (Novo Nordisk files quarterly)
filing = vinci.annual_filings(1)[0]  # the latest annual report
filing.fiscal_year, filing.period_end, filing.viewer_url

fact = filing.fact("ifrs-full:ProfitLoss", instant=False)
fact.value, fact.unit, fact.decimals

filing.facts()  # every fact of the report, including company-specific extensions
```

Search the facts of a report by concept, with their unit, period and dimensions:

```python
report = vinci.annual_report(2024)
report.query("revenue", own_year=True)  # every fact whose concept mentions revenue, no comparatives
report.query("lease liabilities", dimensional=False)  # totals only
report.query(dimensional=True)  # breakdowns: segments, equity components...
```
