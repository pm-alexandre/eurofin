# Python API

## Find a company

```python
from eurofin import Company

vinci = Company("Vinci")  # part of the name; case and accents are ignored
loreal = Company("L'Oréal")  # finds "L'OREAL"
vinci = Company("213800WFQ334R8UXUG83")  # or its LEI
lvmh = Company("MC.PA")  # or its ticker; the suffix picks the exchange (PA, AS, MI, MC, DE...)
vinci = Company("DG")  # a ticker in capitals is tried before names
eiffage = Company("Eiffage", country="FR")  # narrow by filing country
```

If several companies match, `AmbiguousCompany` lists them with their LEI (a company whose
ticker matches comes first). Tickers come from Wikidata and are cached for 30 days. A US
ticker such as `NVDA` gives an error pointing to
[EdgarTools](https://github.com/dgunning/edgartools), which covers US companies.
If none matches, `CompanyNotFound` suggests close names.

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

Printing a statement shows amounts in millions for readability; `to_df()` and every export
use full units.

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

compare(["Vinci", "Bouygues", "Eiffage"], "revenue", years=3)
compare(["Vinci", "Airbus"], "net_income", start=2022, end=2024)
```

Returns one row per company and one column per fiscal year. Run `eurofin items` to list
the available metrics.

## Filings and raw facts

```python
vinci.filings()  # every report, interim ones included (Novo Nordisk files quarterly)
filing = vinci.annual_filings(1)[0]  # the latest annual report
filing.fiscal_year, filing.period_end, filing.viewer_url

fact = filing.fact("ifrs-full:ProfitLoss", instant=False)
fact.value, fact.unit, fact.decimals

filing.facts()  # every fact of the report, including company-specific extensions
```
