# Luxembourg companies (RCS number)

Luxembourg companies file their annual accounts through the eCDF platform, and STATEC's Central
Balance Sheet Office (Centrale des bilans) publishes the public part of every filing as open data
on [data.public.lu](https://data.public.lu/fr/organizations/centrale-des-bilans/): no account,
no key. eurofin reads the balance sheet and income statement of any company, listed or not, line
by line of the standard eCDF forms, and finds companies by name.

Source: STATEC – Centrale des bilans, licence CC BY 4.0. eurofin keeps the figures as filed (it
does not change them); it only selects lines and drops filings replaced by a correction.

!!! note "Always say it is from Luxembourg"
    An RCS number is a letter and digits (`B10807`), which could also be part of a company name,
    so it is never guessed: write `LU:` before it (`LU:B10807`; spaces and dots may stay), or
    pass `country="LU"` / `--country LU`. Numbers starting with `A` (sole traders, named after a
    person) are refused.

!!! warning "A large first download"
    The open data comes as one file per year of filing, about 250 MB each. The first look-up
    downloads the files it needs (the latest two by default, a few minutes on a fast connection),
    keeps only the figures (about 20 MB a year) and never stores the raw file. Later look-ups and
    searches are instant. The file of the current year is refreshed after 30 days.

## What is covered

- The **company's own accounts** (Luxembourg GAAP) filed through eCDF, full or abbreviated.
  Group accounts, and accounts drawn up outside the eCDF forms (most listed groups' parent
  companies, under IFRS), are not in the open data: `consolidated=True` is refused.
- The file of year *Y* holds the accounts of fiscal years starting in *Y − 1*, filed in *Y*.
  **Accounts filed late** (after that year) are in no file.
- Every filing also gives the previous year's figures. A fiscal year whose own accounts were not
  read (or were filed late) is filled from the previous-year column of the next accounts, and
  `check()` says so. STATEC publishes only the lines filled in for the later year, so lines empty
  that year are missing from that column (empty, never guessed).
- One filing per fiscal year: the latest one, once filings cancelled by a correction are dropped
  (STATEC's list of cancelled filings).
- Small companies may keep their income statement confidential: only the balance sheet, which
  still shows the profit for the year, is published.
- Amounts in the currency of the accounts (EUR, USD, GBP...), **to the cent**, as filed.
  `details` gives STATEC's line identifier of every figure (`lu:8_ResultEx_2020`).

| Item | Line of the eCDF forms |
|---|---|
| `revenue`, `gross_margin` | net turnover (full accounts), gross result (abbreviated accounts) |
| `other_operating_income`, `raw_materials_and_external_charges`, `employee_expenses` | other operating income, raw materials and other external charges, staff costs |
| `depreciation_amortisation`, `other_operating_expenses` | value adjustments on formation expenses and tangible and intangible assets, other operating charges |
| `income_from_participations`, `interest_income`, `financial_value_adjustments`, `finance_costs` | income from participating interests, other interest receivable, value adjustments on financial assets, interest payable |
| `income_tax`, `profit_after_tax`, `other_taxes`, `net_income` | tax on profit, profit after taxation, other taxes, profit for the financial year |
| `formation_expenses`, `intangible_assets`, `property_plant_equipment`, `financial_fixed_assets`, `non_current_assets` | formation expenses, intangible, tangible and financial assets, fixed assets |
| `inventories`, `receivables`, `current_investments`, `cash`, `current_assets` | stocks, debtors, investments, cash at bank and in hand, current assets |
| `total_assets`, `total_equity_and_liabilities` | total assets, total capital, reserves and liabilities |
| `share_capital`, `share_premium`, `reserves`, `retained_earnings`, `total_equity` | subscribed capital, share premium, reserves, profit or loss brought forward, capital and reserves |
| `provisions`, `total_liabilities` | provisions, creditors |
| `current_liabilities`, `non_current_liabilities` | creditors within / after one year (abbreviated accounts; full accounts split creditors by kind) |

The income statement is filed as a signed sum: **charges are negative** and the lines add up to
the result, so values are shown as filed. There is no operating profit or profit before tax line
in the Luxembourg forms. Luxembourg annual accounts have no cash flow statement.

## Python

```python
from eurofin import LuxembourgCompany

rtl = LuxembourgCompany("B10807")  # RTL Group S.A.
rtl.financials().income_statement()
rtl.financials(start=2021).balance_sheet()  # one more yearly file per older year
rtl.facts("net_income")
```

## Command line

```powershell
eurofin search "rtl group" --source lu     # find the RCS number
eurofin show LU:B10807 -s all
eurofin items --source lu
```

## How reliable the figures are

- The parser was checked against STATEC's own XML files: all 20,471 forms filed in the second
  quarter of 2025 that are in both give the same values, current and previous year.
- RTL Group S.A.'s figures equal its published 2024 annual report: profit for the year
  12,704,078 euros (2023: 69,677,341), share premium 3,296,898,772, profit brought forward
  70,963,534.
- eCDF validates the forms when they are filed: in the 106,000 forms of fiscal 2024, the
  income statement lines add up to the profit after tax, and total assets equal total
  liabilities, every time. `check()` still verifies these totals (and that the balance sheet and
  the income statement give the same profit) for every year read from its own accounts.
