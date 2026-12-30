# Estonian companies (registry code)

eurofin reads the **key figures of every Estonian company's annual report** from the open
data of the e-Business Register (Registrite ja Infosüsteemide Keskus, RIK), licensed
CC BY 4.0. No account or key is needed. Companies can be found by name.

**Nothing to install:** [look up and compare the largest Estonian companies online](https://pm-alexandre.github.io/eurofin/lookup/).

New to eurofin? Start with the [guide with examples](guides/estonian-company-accounts-python.md).

!!! note "Always say it is Estonian"
    Like every national number other than a French SIREN, an Estonian registry code
    (8 digits: `10238429`) is never guessed: write `EE:` before it, or pass `country="EE"` /
    `--country EE`.

## What is covered

- About 260,000 annual reports a year, **from fiscal year 2019**: companies, and
  non-profits (flagged by `check()`).
- About 15 **key figures** per report, not full statements:

| Item | Element | Statement |
|------|---------|-----------|
| `revenue` | `Revenue` | income |
| `employee_expenses` | `EmployeeExpense` | income |
| `depreciation_amortisation` | `DepreciationAndImpairmentLossReversal` | income |
| `operating_income` | `TotalProfitLoss` | income |
| `profit_before_tax` | `TotalProfitLossBeforeTax` | income |
| `net_income` | `TotalAnnualPeriodProfitLoss` | income |
| `non_current_assets`, `current_assets`, `cash`, `total_assets` | `NonCurrentAssets`, `CurrentAssets`, `CashAndCashEquivalents`, `Assets` | balance |
| `share_capital`, `total_equity` | `IssuedCapital`, `Equity` | balance |
| `non_current_liabilities`, `current_liabilities`, `total_liabilities` | `NonCurrentLiabilities`, `CurrentLiabilities`, their sum | balance |

- The **company's own figures** by default, and the **group's** with `consolidated=True`
  (group reports give each element again with the suffix `Consolidated`).
- No cash flow statement.

## Python

```python
from eurofin import EstonianCompany

horticom = EstonianCompany("10003666")
horticom.financials().income_statement()  # the company's own figures
horticom.financials(consolidated=True).balance_sheet()  # the group
horticom.facts("revenue")  # every year since 2019
```

`compare(["EE:10003666", "LV:40003032949"], "net_margin")` works too.

## Command line

```powershell
eurofin search "tallink grupp" --source ee   # find the registry code
eurofin show EE:10003666 -s all
eurofin show EE:10238429 --consolidated
eurofin history EE:10003666 net_income
eurofin items --source ee                     # items and the elements behind them
```

## Sales by activity or country

Most annual reports split the year's sales by activity, and many by country of the customers
(eurofin 0.8.0 or later):

```python
selver = EstonianCompany("10379733")
selver.sales("activity", start=2025)  # groceries, but also services and rents
horticom.sales("country", start=2024)
```

```powershell
eurofin sales EE:10379733
eurofin sales EE:10003666 --by country
```

Check the `scope` column before using a split. The register does not say whose sales they are, so
eurofin compares the total with both revenues of the report: `company`, `group`, or `unclear` when
it matches neither. In the 2024 reports of companies with a group, the split by country nearly
always covers the group and the split by activity the company alone.

Activities use EMTAK codes, the Estonian version of NACE. `name` gives the broad activity (the
first two digits); the codes changed with EMTAK 2025, so an activity can move to another code from
one year to the next. A company chooses the codes it declares: one that reports everything under
one code may still have other activities.

## Downloads and cache

The register publishes bulk files, not a per-company service (that needs a contract):

- the general data of every report (21 MB, zipped);
- one file of report elements per fiscal year (about 24 MB, zipped);
- the register's names, for name search (19 MB);
- sales by activity (12 MB) and by country (4 MB), for `sales()` only.

eurofin downloads a file the first time it needs it (only the fiscal years asked for), keeps
the few columns it uses as compact arrays in its cache, and downloads it again when it is more
than 30 days old. The first call can take a minute or two; the next ones take well under a
second, for any Estonian company.

## Sign conventions and checks

- Amounts are in euros, as filed. Expenses (staff costs, depreciation) are negative in the
  reports themselves: nothing is flipped.
- Companies reporting under **IFRS** (most listed companies, e.g. Tallink Grupp) file a PDF:
  the register then gives only their **revenue** and **total assets** (and headcount).
  `check()` says so for each year. Tallink Grupp's 2022 figures equal its ESEF report.
- Equity plus current and non-current liabilities equals total assets in 99.8% of the reports
  (100% of group reports): provisions are within liabilities.
- A fiscal year that does not last 12 months, a non-profit's report and a report without
  figures are flagged by `check()`.
- Sole traders (natural persons) are left out of name search.

Data: Estonian e-Business Register open data, CC BY 4.0,
<https://avaandmed.ariregister.rik.ee/en/downloading-open-data>.
