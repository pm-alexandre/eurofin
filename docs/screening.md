# Ranking companies

In some countries every company files its accounts as open data. There, eurofin can rank all of
them, listed or not, by one figure or ratio: the largest employers' payroll, the biggest loss
makers, the groups with the most assets, the most profitable companies above a given size.

| Country | Companies | Data | Speed |
|---------|-----------|------|-------|
| Estonia (`EE`) | about 250,000 reports a year, from 2019 | the e-Business Register's open data, cached locally (see [Estonian companies](estonian-companies.md)) | a few seconds once the files are cached |
| Latvia (`LV`) | every annual report filed as data, from 2006 | SQL queries on the national open data portal | about 3 seconds; a ratio over every company about 25 seconds, a few seconds with `min_revenue` |
| Romania (`RO`) | about 970,000 companies' accounts a year (company accounts only) | ANAF's yearly files on data.gov.ro (about 90 MB, cached compressed; see [Romanian companies](romanian-companies.md)) | about 90 seconds the first time for a year, then about 3 seconds |

## Python

```python
from eurofin import screen, screen_metrics

screen("EE", "revenue", year=2024, top=20)  # the 20 largest Estonian companies
screen("LV", "net_income", ascending=True)  # the largest Latvian losses, latest year
screen("EE", "total_assets", consolidated=True)  # groups, by their consolidated figures
screen("EE", "net_margin", min_revenue=10e6)  # ratios, among companies above EUR 10m
screen("RO", "revenue", year=2024, top=20)  # the 20 largest Romanian companies
screen_metrics("LV")  # the metrics a country can be ranked on
```

The result is a DataFrame, one row per company:

| column | meaning |
|--------|---------|
| `rank` | 1 for the largest value (the smallest with `ascending=True`) |
| `company` | registered name |
| `id` | `EE:<registry code>`, `LV:<registration number>` or `RO:<CUI>`: pass it to `open_company`, `eurofin show` or `compare` |
| `fiscal_year`, `period_end` | the fiscal year and its closing date |
| `value` | in full currency units, signed as in the statements (costs and losses negative); for a ratio, a fraction (0.12 = 12 %) or a multiple |
| `currency` | `EUR` (Latvian reports before 2014: `LVL`), `RON` for Romania |
| `concept` | the element or column read (`ee:Revenue`, `ee:pdf:Müügitulu`, `lv:net_turnover`, `ro:I13`), or the ratio's formula (`net_income / revenue`) |
| `accounts` | `company`, `group` or `non-profit` |

Without `year`, the latest fiscal year most companies have filed for is used: annual reports
are due by mid-year, so in December 2026 it is 2025, in March 2026 it is 2024.

## The fastest-growing companies

From version 0.8.0, `since=` ranks by growth in %, from that fiscal year to `year`:

```python
screen("EE", since=2019, min_revenue=50e6)  # Estonian companies above EUR 50m in both years
screen("LV", "total_assets", since=2020, ascending=True)  # the largest falls
```

```bash
eurofin screen EE --since 2019 --min-revenue 50e6
```

Four columns are added: `start_year`, `start_value`, `change` and `change_pct` (0.32 for +32 %).

- `min_revenue` applies to **both years**, and is 1 million unless you give another amount: tiny
  companies can grow a thousandfold and would fill the ranking.
- Left out, because their growth cannot be measured: companies missing one of the two years, or
  whose starting figure is zero or a loss, or whose currency or length of fiscal year changed.
- Growth is not adjusted for inflation, and can come from a merger or a change of activity: check
  the years in between with `eurofin history EE:10069659 revenue`.
- Only line items can be ranked this way, not ratios. The Romanian data does not say how long a
  fiscal year lasted, so a company's first, shorter year is not detected there.

## By sector (Romania)

Romanian accounts carry the company's activity code (CAEN, the Romanian version of the EU's
NACE classification), as filed with each year's accounts. `sector=` keeps the companies whose
code starts with the digits given:

```python
screen("RO", "revenue", sector="29")  # motor vehicles and parts: Dacia, Ford, Bosch...
screen("RO", "net_income", sector="6201", top=10)  # software development
screen("RO", "net_margin", sector="47", min_revenue=100e6)  # retail trade, above 100m lei
```

`eurofin screen RO --sector 29` from the command line. The Estonian and Latvian open data
carry no activity code.

## Ratios and a minimum size

Ratios are those of [`fin.ratios()`](python-api.md#ratios), with the same formulas, among those
whose inputs the national data has: `net_margin`, `return_on_equity`, `return_on_assets`,
`equity_ratio`, `asset_turnover` and, for Estonia, `operating_margin`. `screen_metrics("EE")`
lists them. A company missing an input, or whose ratio divides by zero, is left out.

Ratios of tiny companies are extreme (a 5,000 % margin on EUR 1,000 of revenue), so rank them
with a minimum revenue: `min_revenue=10e6` keeps companies whose revenue for the year is at
least 10 million (in the report's currency). It works with line items too:
`screen("LV", "net_income", ascending=True, min_revenue=100e6)` gives the largest losses among
companies above EUR 100m.

## Command line

```bash
eurofin screen EE                                 # largest Estonian companies by revenue
eurofin screen LV -m net_income --ascending       # largest Latvian losses
eurofin screen EE -m employee_expenses --ascending -n 50   # the largest payrolls (costs are negative)
eurofin screen LV -y 2024 --consolidated -n 200 -o lv-groups.xlsx
eurofin screen EE -m return_on_equity --min-revenue 50e6     # percentages are shown as such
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

## Figures as filed

Rankings show each company's figures exactly as it filed them, errors included. In Romania's
2024 accounts, a company with eight employees and no turnover reports about a trillion lei of
assets, and so tops the total assets ranking. `min_revenue` leaves such outliers out, and
opening the company (`eurofin show RO:<CUI> --from 2019`) shows whether a figure is plausible.
