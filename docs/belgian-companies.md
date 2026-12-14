# Belgian companies (enterprise number)

Every Belgian company files its annual accounts with the Central Balance Sheet Office of the
National Bank of Belgium (NBB), which publishes them on its free consultation site,
[consult.cbso.nbb.be](https://consult.cbso.nbb.be): no account, no key. eurofin reads the
figures of the accounts filed in the structured format, by heading code of the Belgian standard
format, for any company, listed or not, and finds companies by name.

Source: National Bank of Belgium, Central Balance Sheet Office. The NBB allows the information on
its sites to be reused freely, provided it is kept intact and the NBB is cited as the source.

!!! note "Always say it is Belgian"
    An enterprise number has 10 digits, like a Swedish or Polish number, so it is never guessed:
    write `BE:` before it (`BE:0403170701`; dots, spaces and the `BE` VAT prefix may stay), or
    pass `country="BE"` / `--country BE`. The modulus-97 check digits are verified, so a
    mistyped number is refused.

## What is covered

- Accounts **filed in the structured format on the NBB's current platform, from 2022** (whatever
  the fiscal year). Older filings, and accounts filed as PDF, carry no figures to read:
  `check()` lists those years.
- The **company's own accounts** (Belgian GAAP). Group accounts are published as PDF only, so
  `consolidated=True` is refused with that reason.
- One filing per fiscal year: when a company filed the same accounts in several languages, or a
  correction, the latest filing is read.
- Amounts in the currency of the accounts (EUR), **to the cent**, as filed. `details` gives the
  heading code of every figure (`be:9904`).
- The full, abbreviated and micro models share the heading codes. Small companies may publish
  their **gross operating margin** (`gross_margin`, 9900) instead of their turnover.

| Item | Heading of the Belgian standard format |
|---|---|
| `revenue`, `operating_revenue`, `gross_margin` | turnover (70), operating income (70/76A), gross operating margin (9900) |
| `raw_materials_and_goods`, `services_and_other_goods` | raw materials, consumables and goods for resale (60), services and other goods (61) |
| `employee_expenses`, `depreciation_amortisation`, `operating_expenses` | remuneration and social security (62), depreciation (630), operating charges (60/66A) |
| `operating_income` | operating profit or loss (9901) |
| `finance_income`, `finance_costs` | financial income (75/76B), financial charges (65/66B) |
| `profit_before_tax`, `income_tax`, `net_income` | profit before taxes (9903), income taxes (67/77), profit for the period (9904) |
| `intangible_assets`, `property_plant_equipment`, `financial_fixed_assets`, `non_current_assets` | intangible (21), tangible (22/27), financial (28) and total fixed assets (21/28) |
| `inventories`, `receivables`, `current_investments`, `cash`, `current_assets` | stocks (3), amounts receivable within one year (40/41), current investments (50/53), cash (54/58), current assets (29/58) |
| `total_assets` | total assets (20/58) |
| `share_capital`, `total_equity`, `provisions` | contribution or capital (10/11), equity (10/15), provisions and deferred taxes (16) |
| `non_current_liabilities`, `current_liabilities`, `total_liabilities` | amounts payable after more than one year (17), within one year (42/48), total (17/49) |
| `total_equity_and_liabilities` | total liabilities (10/49) |

Charges and taxes are shown negative. Belgian annual accounts have no cash flow statement.

## Python

```python
from eurofin import BelgianCompany

electrabel = BelgianCompany("0403.170.701")
electrabel.financials().income_statement()
electrabel.financials().balance_sheet()
electrabel.facts("net_income")
```

## Command line

```powershell
eurofin search colruyt --source be          # find the enterprise number
eurofin show BE:0403170701 -s all
eurofin compare BE:0403170701 BE:0400378485 --metric net_income
eurofin items --source be
```

## How reliable the figures are

The figures are the ones the company filed, never corrected:

- Electrabel's 2025 accounts equal the PDF the NBB publishes for the same filing: turnover
  13,083,049,444, operating profit 1,241,821,336, profit before taxes 5,023,357,980, income taxes
  23,328,155, profit for the period 5,000,029,826, total assets 20,524,145,594, equity
  10,209,056,283 euros.
- Charges are filed positive: operating income − operating charges = operating profit, and
  profit before taxes − taxes = profit for the period. A charge filed with the wrong sign (the
  subtotal only adds up reversed) is left empty rather than guessed, and `check()` says why.
- `check()` also reports totals that do not add up, to the cent: profit before taxes against
  operating profit and financial result, total assets against formation expenses, fixed and
  current assets, and against total liabilities, equity plus provisions plus amounts payable.
- The NBB limits the rate of requests: eurofin waits about a second between calls, slows down
  when asked to, and caches every filing it read (only its figures: never the names and
  addresses the filing also holds).
