# Norwegian companies (organisation number)

Every Norwegian limited company files annual accounts with the Register of Company Accounts
(Regnskapsregisteret, Brønnøysund Register Centre), which publishes their key figures through a
free API: no account, no key (Norwegian Licence for Open Government Data, NLOD). eurofin reads
them for any company, listed or not, and finds companies by name in the open register of legal
entities (Enhetsregisteret).

!!! note "Always say it is Norwegian"
    An organisation number has 9 digits, like a French SIREN, so it is never guessed: write
    `NO:` before it (`NO:923609016`; spaces, a `NO` prefix and the `MVA` suffix may stay), or
    pass `country="NO"` / `--country NO`. The check digit is verified, so a mistyped number is
    refused.

## What is covered

- The **last three years** each company filed: the register's API publishes no older years
  (they exist only as PDF copies).
- The **company's own accounts** by default, and a parent company's **group accounts** with
  `consolidated=True` / `--consolidated`.
- Amounts in the **currency of the accounts** (NOK, sometimes USD or EUR: Equinor reports in
  dollars), whole units as published. `details` gives the unit the company drew its accounts up
  in (`decimals` -3 for thousands, -6 for millions).

| Item | Figure of the published accounts |
|---|---|
| `revenue` | sales revenue (salgsinntekter) |
| `operating_revenue` | total operating revenue (sum driftsinntekter) |
| `employee_expenses`, `operating_expenses` | payroll expenses, total operating expenses (shown negative) |
| `operating_income` | operating profit (driftsresultat) |
| `finance_income`, `finance_costs`, `financial_result` | financial income, expenses (shown negative), net financial items |
| `profit_before_tax`, `income_tax`, `net_income` | ordinary profit before tax, tax charge (shown negative), profit for the year |
| `goodwill`, `non_current_assets` | goodwill, fixed assets |
| `inventories`, `receivables`, `current_investments`, `cash`, `current_assets` | inventories, receivables, investments, bank deposits and cash, current assets |
| `total_assets` | total assets |
| `paid_in_equity`, `retained_earnings`, `total_equity` | paid-in and earned equity, total equity |
| `non_current_liabilities`, `current_liabilities`, `total_liabilities` | long-term, short-term and total debt (provisions included) |
| `total_equity_and_liabilities` | total equity and debt |

- No cash flow figures are published.
- Banks, insurers and other financial institutions follow other accounting rules: the API
  returns an error for them, and eurofin says so.

## Python

```python
from eurofin import NorwegianCompany

equinor = NorwegianCompany("923609016")
equinor.financials(consolidated=True).income_statement()  # the group, in dollars
equinor.financials().balance_sheet()  # Equinor ASA itself
equinor.facts("net_income", consolidated=True)
```

## Command line

```powershell
eurofin search "kiwi norge" --source no      # find the organisation number
eurofin show NO:923609016 --consolidated -s all
eurofin compare NO:923609016 NO:975959171 --metric net_income
eurofin items --source no
```

## How reliable the figures are

The figures are the register's, never corrected:

- Equinor's group figures equal its ESEF annual reports for 2023 to 2025: net income
  (11,904 / 8,829 / 5,058 million dollars), profit before tax, tax, operating income, total
  assets and equity.
- Expenses and the tax charge are published positive, so operating revenue − operating expenses
  = operating profit, and profit before tax − tax = profit for the year. That holds in nearly
  every one of 600 accounts checked; a negative tax charge is a tax income.
- A few companies file an expense with the wrong sign: the subtotal then only adds up if the
  sign is reversed (40 GRADER AS's 2023 financial expenses, -101,122 kroner, while their only
  component, interest, is +101,122). eurofin leaves that value empty rather than guess, and
  `check()` says why.
- `check()` also reports totals that do not add up (total assets against fixed plus current
  assets, and against equity plus debt), within the rounding of the accounts.
