# Latvian companies (registration number)

eurofin reads the **annual reports of Latvian companies** from the open data of the Register of
Enterprises (Uzņēmumu reģistrs) on the national open data portal (`data.gov.lv`, CC0). No
account or key is needed. Companies can be found by name.

**Nothing to install:** [look up and compare the largest Latvian companies online](https://pm-alexandre.github.io/eurofin/lookup/).

!!! note "Always say it is Latvian"
    Like every national number other than a French SIREN, a Latvian registration number
    (11 digits: `40003032949`) is never guessed: write `LV:` before it, or pass
    `country="LV"` / `--country LV`.

## What is covered

- The figures of every annual report filed electronically, **from 2006**: balance sheet,
  income statement and, when the company prepared one, cash flow statement. Amounts are in lats
  (LVL) until 2013 and in euros from 2014; `check()` says when a year is not in euros.
- The **company's own accounts** by default, and the **consolidated accounts of a group** with
  `consolidated=True`.
- Non-profit organisations' annual reports (associations, foundations) are read too, and
  flagged by `check()`.

## Python

```python
from eurofin import LatvianCompany

latvenergo = LatvianCompany("40003032949")
latvenergo.financials().income_statement()  # the company's own accounts
latvenergo.financials(consolidated=True).balance_sheet()  # the group
latvenergo.facts("revenue")  # every year since 2006
```

`compare(["LV:40003032949", "LV:40103023035"], "net_margin")` works too, and
`compare(..., consolidated=True)` compares Latvian groups with listed ones.

## Command line

```powershell
eurofin search "rīgas ūdens" --source lv   # find the registration number
eurofin show LV:40003032949 -s all
eurofin show LV:40003032949 --consolidated   # the group's accounts
eurofin history LV:40003032949 net_income
eurofin items --source lv                  # the data column behind each line item
```

## Good to know

- The register publishes each report as a **fixed set of columns**, the same for every
  company (`net_turnover`, `total_assets`...). Each value keeps its column (`lv:net_turnover`),
  the amount as filed, the rounding (`decimals`: `-3` for reports in thousands, which are scaled
  back to full units) and the currency. `eurofin items --source lv` lists the columns.
- **Signs.** Expenses are given as positive costs; eurofin shows them negative. The details
  keep the value as filed (`xbrl_value`) and the sign applied.
- **No operating profit line**: the data has none, so `operating_income` (and the operating
  margin) is missing rather than computed from other lines.
- Staff costs and depreciation exist only for income statements by nature of expense; cost of
  sales and gross profit only for those by function.
- **Provisions** are listed apart from liabilities: `non_current_liabilities` excludes them,
  `total_liabilities` is liabilities and provisions.
- **Cash flow**: only the operating, investing and financing totals and the change in cash are
  read. The detailed lines are left out, because their sign differs from one report to the
  next. About one report in five has totals that do not add up to the change between its
  opening and closing cash: those totals are left out, with a note from `check()`, and so is a
  change in cash that disagrees with the opening and closing balances. The exchange-rate line is
  accepted with either sign, because some companies publish it reversed (Lidl from 2022 to 2024).
- When a year's report was converted into data twice, the latest conversion is used.
- When the published net income differs from profit before tax less taxes, both are shown as
  published and `check()` says so (for example after the 2017 tax reform, the deferred tax
  released by some companies appears in no line).

## How the figures were checked

The test fixtures are the reports of Latvenergo AS (company and group, 2023 to 2025, and 2011 in
lats). The 2023 group figures match Latvenergo's consolidated ESEF annual report line by line:
revenue, profit before tax, net profit, total assets, equity, cash, current liabilities and
operating cash flow. Across 40 companies sampled at random, every balance sheet balances.
