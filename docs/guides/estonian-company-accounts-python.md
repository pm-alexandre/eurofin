---
title: Get Estonian company financial data in Python
description: Read the revenue, profit and balance sheet of any Estonian company in Python, from the e-Business Register's open data. Free, no account or API key.
---

# Get Estonian company financial data in Python

Estonia publishes the key figures of every company's annual report as open data, listed or not.
The files are large and split by year. eurofin downloads the ones you need and returns a
pandas table for the company you ask for. You don't need an account or an API key.

```powershell
pip install eurofin
```

## Find the company

```python
from eurofin import find_company

find_company("Selver", sources=["ee"])
```

The first row is `Selver AS`, with the id `EE:10379733`. The 8 digits are its registry code.

## Read its accounts

```python
from eurofin import EstonianCompany

selver = EstonianCompany("10379733")
selver.financials().income_statement()
```

```text
<Statement Selver AS — income (EUR millions)>
fiscal_year               2023 2024 2025
item
revenue                    628  621  622
employee_expenses          -55  -55  -58
depreciation_amortisation  -12  -12  -12
operating_income            16   12    7
profit_before_tax           18   14   10
net_income                  17   13   10
```

`balance_sheet()` works the same way. For a group's accounts, when the company files them, use
`financials(consolidated=True)`.

The first call downloads the register's files and can take a minute or two. After that, any
Estonian company takes less than a second.

## Compare companies over time

This compares the revenue of six supermarket companies since 2019:

```python
import pandas as pd

from eurofin import EstonianCompany

codes = {
    "Selver": "10379733",
    "Maxima": "10765896",
    "Rimi": "10263574",
    "Grossi": "10054238",  # AS OG Elektra
    "Prisma": "10569681",
    "Lidl": "14131773",
}
revenue = pd.DataFrame(
    {name: EstonianCompany(code).facts("revenue")["value"] for name, code in codes.items()}
)
(revenue / 1e6).round(1)
```

```text
             Selver  Maxima   Rimi  Grossi  Prisma   Lidl
fiscal_year
2019          471.2   486.3  390.5   157.2   166.5    NaN
2020          523.4   502.9  382.5   170.5   172.5    NaN
2021          575.1   519.8  408.7   183.1   189.1    NaN
2022          601.9   546.4  440.7   207.7   204.1  136.6
2023          627.8   593.3  471.1   229.5   219.6  156.7
2024          620.8   598.7  483.0   252.6   205.9  151.5
2025          622.0   600.9  485.0   288.2   207.7  169.5
```

![Line chart of the revenue of six Estonian supermarket companies from 2019 to 2025: Grossi grew 83%, Selver, Maxima, Rimi and Prisma 24 to 32%](../assets/guides/estonia-supermarkets.png)

Lidl opened its first stores in 2022, so its earlier years are empty. Its financial year runs
from March to February. Coop is left out because its stores belong to separate regional
cooperatives. The figures are not adjusted for inflation. They
cover everything each company does, which can go beyond its supermarkets: Grossi's are those of AS OG
Elektra as a whole.

## Rank every company in the country

```python
from eurofin import screen

screen("EE", "revenue", year=2025, top=5)
```

You can also rank by profit, total assets or a ratio such as `net_margin`: see
[Ranking companies](../screening.md).

## What the data does not include

- The register gives about 15 key figures per report. There is no cash flow statement.
- Most companies that report under IFRS file a PDF. For those, only revenue and total assets are
  available.
- Reports start with fiscal year 2019.

All the items and their definitions are in [Estonian companies](../estonian-companies.md).

Data: Estonian e-Business Register open data, CC BY 4.0.
