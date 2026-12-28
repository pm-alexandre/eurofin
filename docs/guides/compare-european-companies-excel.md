---
title: Compare European companies in Excel
description: Put the revenue, profit or margin of several European listed groups in one Excel file, from their official annual reports. One command, no copying from PDFs.
---

# Compare European companies in Excel

European groups name and lay out their accounts differently, so comparing them usually means
retyping figures from several PDF reports. eurofin reads the official filings and saves the
comparison as an Excel file.

You need [Python](https://www.python.org/downloads/). Then, in a terminal:

```powershell
pip install eurofin
```

## One figure, several companies

```powershell
eurofin compare vinci inditex stellantis --metric revenue --millions -o revenue.xlsx
```

| company | 2023 | 2024 | 2025 |
|---|---:|---:|---:|
| Vinci | 69,619 | 72,459 | 75,372 |
| Inditex | 35,947 | 38,632 | 39,864 |
| Stellantis | 189,544 | 156,878 | 153,508 |

The file has this table, in millions of euros. Add
`--from 2021` to go further back.

Replace `revenue` with another line, such as `net_income` or `total_assets`, or with a ratio,
such as `operating_margin`. `eurofin items` lists them all.

To paste into a workbook that is already open, copy the table instead, then press Ctrl+V:

```powershell
eurofin compare vinci inditex stellantis --metric revenue --millions --copy
```

Decimal marks follow your computer's settings, so the numbers arrive as numbers.

## All the statements of one company

```powershell
eurofin show vinci -s all -o vinci.xlsx
```

The workbook has a sheet for each statement, and one that gives the source of every figure: its tag
in the report, its period and its unit.

## Several figures at once, with Python

```python
import pandas as pd

from eurofin import compare

groups = ["Vinci", "Inditex", "Stellantis"]
with pd.ExcelWriter("comparison.xlsx") as workbook:
    for metric in ["revenue", "net_income", "operating_margin"]:
        compare(groups, metric).to_excel(workbook, sheet_name=metric)
```

This writes one sheet per figure, with amounts in full euros.

## Before you compare

- **Currencies are not converted.** Carlsberg reports in Danish kroner and Heineken in euros, so their
  revenues can't be compared directly. Ratios such as `operating_margin` can.
- **Financial years differ.** Some groups close in March or September.
- **Some cells can be empty.** eurofin shows the latest reports available for each group, and
  filings.xbrl.org receives some of them late. A missing year stays empty.
- **Some groups are missing.** German listed groups are not available: see
  [Countries and sources](../coverage.md).
- **The first run is slower.** Each report is downloaded once, then kept on your computer.
