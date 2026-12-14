# Romanian companies (CUI)

Every Romanian company files its annual financial statements with the tax administration,
ANAF, which publishes about twenty indicators of each through a free web service: no account,
no key. eurofin reads them for any company, listed or not.

!!! note "Always say it is Romanian"
    Like every national number other than a French SIREN, a fiscal code is never guessed: write
    `RO:` before it (`RO:160796`, the `RO` VAT prefix may stay: `RO:RO160796`), or pass
    `country="RO"` / `--country RO`. The check digit is verified, so a mistyped code is refused.

## What is covered

- Fiscal years **2019 onwards** (ANAF's web service), the company's own accounts (individual
  statements). Groups' consolidated accounts are not published as data.
- Amounts in **lei (RON)**, whole units, as published:

| Item | ANAF indicators |
|---|---|
| `revenue` | I13 net turnover (cifra de afaceri netă) |
| `total_income`, `total_expenses` | I14, I15 (expenses shown negative) |
| `profit_before_tax` | I16 − I17 (gross profit − gross loss) |
| `net_income` | I18 − I19 (net profit − net loss) |
| `non_current_assets`, `current_assets` | I1, I2 |
| `inventories`, `receivables`, `cash` | I3, I4, I5 |
| `prepaid_expenses` | I6 |
| `total_assets` | I1 + I2 + I6, the form's total |
| `total_liabilities` (debts), `deferred_income`, `provisions` | I7, I8, I9 |
| `share_capital`, `total_equity` | I11, I10 |

- `employees()`: the average number of employees (I20) per year.
- No cash flow figures are published.

Total assets are the form's own total: fixed assets, current assets and prepaid expenses. In
every one of the 968,704 accounts filed for fiscal 2024 they equal debts, deferred income,
provisions and equity. For a company reporting under IFRS, the form is a conversion of its
IFRS statements, and the form's total can differ marginally from the IFRS balance sheet's
(0.004% for Nuclearelectrica in 2022).

## Python

```python
from eurofin import RomanianCompany

dacia = RomanianCompany("160796")
dacia.financials().income_statement()
dacia.financials(start=2019).ratios()
dacia.facts("revenue")  # every year from 2019
dacia.employees()
```

## Command line

```powershell
eurofin show RO:160796 -s all
eurofin history RO:160796 net_income
eurofin compare RO:160796 RO:1590082 --metric revenue
eurofin items --source ro
```

ANAF has no name search. A company's fiscal code is on its invoices and website, and in the
trade register.

## Ranking every company

```python
from eurofin import screen

screen("RO", "revenue", year=2024, top=20)  # the 20 largest Romanian companies
screen("RO", "net_margin", min_revenue=1e9)  # the most profitable above 1 billion lei
screen("RO", "revenue", sector="29")  # by activity code (CAEN / NACE): car makers and parts
```

`eurofin screen RO -m net_income --ascending` from the command line. Rankings read ANAF's yearly
files on data.gov.ro, every company of the year (about 970,000), downloaded once per year (about
90 MB, a minute or so) and cached. Names come from ANAF's identification service for the companies
shown; a natural person is shown by CUI only. See [Ranking companies](screening.md).

## Speed and limits

Each fiscal year is one request to ANAF, at most one per second as ANAF asks. The first look at
a company therefore takes a few seconds; answers are cached. Recent years are asked again after
a month (accounts can be corrected), and years not yet published after a week.

Data: ANAF, published on data.gov.ro under CC BY 4.0.
