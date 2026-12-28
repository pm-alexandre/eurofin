---
title: Read an ESEF annual report in Python
description: Turn the ESEF (inline XBRL) annual report of a European listed company into pandas tables, with the original XBRL tag kept next to each figure.
---

# Read an ESEF annual report in Python

Groups listed in the EU publish their annual report in the ESEF format: a web page with XBRL
tags inside. The tags make the figures readable by a program, but each report is a large file
with its own tags, periods and signs to sort out.

eurofin finds the report on [filings.xbrl.org](https://filings.xbrl.org), a free public
collection, and returns the statements as pandas tables.

```powershell
pip install eurofin
```

## Get the income statement

```python
from eurofin import Company

kone = Company("Kone")
income = kone.financials().income_statement()
income
```

```text
<Statement KONE OYJ — income (EUR millions; per-share items in EUR)>
fiscal_year                          2023    2024    2025
item
revenue                            10,952  11,098  11,245
operating_income                    1,200   1,249   1,336
...
net_income                            932     961     992
...
eps_basic                            1.79    1.84    1.89
```

`balance_sheet()` and `cash_flow()` work the same way. `income.to_df()` gives a plain DataFrame
in full euros.

## See which tag a figure comes from

```python
income.details[["item", "fiscal_year", "value", "concept", "decimals", "period_end"]].head(3)
```

```text
      item  fiscal_year         value            concept  decimals  period_end
0  revenue         2023  1.095230e+10  ifrs-full:Revenue        -5  2023-12-31
1  revenue         2024  1.109840e+10  ifrs-full:Revenue        -5  2024-12-31
2  revenue         2025  1.124520e+10  ifrs-full:Revenue        -5  2025-12-31
```

`decimals` is the precision the company declared: `-5` means rounded to the nearest 100,000.

## Read every tagged figure

The statements keep the main lines. To search everything the report contains, including the
company's own tags and breakdowns:

```python
report = kone.annual_report()  # the latest one
report.query("Revenue", own_year=True)
report.package_link  # download link of the original ESEF file
```

`report.query()` without a search word returns all the numeric facts.

## What to know first

- **Coverage:** ESEF reports start with fiscal year 2020 or 2021, depending on the country. German
  groups are missing, because filings.xbrl.org has no reports for them. See
  [Countries and sources](../coverage.md).
- **Your own files:** eurofin reads reports from filings.xbrl.org. It doesn't open an ESEF file saved
  on your computer. [Arelle](https://arelle.org), an open-source XBRL tool, does.
- **Missing figures:** a figure the company did not tag stays empty (`NaN`).

How signs, units and missing values are handled is explained in
[How numbers are produced](../data.md).
