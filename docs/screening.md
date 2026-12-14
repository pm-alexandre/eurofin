# Ranking companies

In some countries every company files its accounts as open data. There, eurofin can rank all of
them, listed or not, by one figure: the largest employers' payroll, the biggest loss makers,
the groups with the most assets.

| Country | Companies | Data | Speed |
|---------|-----------|------|-------|
| Estonia (`EE`) | about 250,000 reports a year, from 2019 | the e-Business Register's open data, cached locally (see [Estonian companies](estonian-companies.md)) | a few seconds once the files are cached |
| Latvia (`LV`) | every annual report filed as data, from 2006 | an SQL query on the national open data portal | about 3 seconds |

## Python

```python
from eurofin import screen, screen_metrics

screen("EE", "revenue", year=2024, top=20)  # the 20 largest Estonian companies
screen("LV", "net_income", ascending=True)  # the largest Latvian losses, latest year
screen("EE", "total_assets", consolidated=True)  # groups, by their consolidated figures
screen_metrics("LV")  # the metrics a country can be ranked on
```

The result is a DataFrame, one row per company:

| column | meaning |
|--------|---------|
| `rank` | 1 for the largest value (the smallest with `ascending=True`) |
| `company` | registered name |
| `id` | `EE:<registry code>` or `LV:<registration number>`: pass it to `open_company`, `eurofin show` or `compare` |
| `fiscal_year`, `period_end` | the fiscal year and its closing date |
| `value` | in full currency units, signed as in the statements (costs and losses negative) |
| `currency` | `EUR` (Latvian reports before 2014: `LVL`) |
| `concept` | the element or column read (`ee:Revenue`, `ee:pdf:Müügitulu`, `lv:net_turnover`) |
| `accounts` | `company`, `group` or `non-profit` |

Without `year`, the latest fiscal year most companies have filed for is used: annual reports
are due by mid-year, so in December 2026 it is 2025, in March 2026 it is 2024.

## Command line

```bash
eurofin screen EE                                 # largest Estonian companies by revenue
eurofin screen LV -m net_income --ascending       # largest Latvian losses
eurofin screen EE -m employee_expenses --ascending -n 50   # the largest payrolls (costs are negative)
eurofin screen LV -y 2024 --consolidated -n 200 -o lv-groups.xlsx
```

## Same numbers as the company's own statements

A ranked value is the one `EstonianCompany(code).financials()` or
`LatvianCompany(regcode).financials()` returns for that company and year: the same report is
picked (the latest filed for the fiscal year), the same element or column is read, with the same
sign and scale. A company that does not report the figure is left out rather than ranked as
zero: an Estonian company reporting under IFRS files a PDF and gives only its revenue and total
assets, so it is missing from a ranking on net income.

Keep in mind what is being compared:

- Company figures (the default) and group figures (`consolidated=True`) are ranked apart. A
  holding company and its sub-holding can both appear in a group ranking with the same figures.
- Estonian banks' "revenue" (`ee:pdf:Müügitulu`) is what they report as such in their PDF
  filing, not a turnover comparable to a retailer's.
- The ranking covers the reports published so far: a company that has not filed for the year
  yet is missing.
