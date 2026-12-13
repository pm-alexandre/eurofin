# Finnish companies (Business ID)

eurofin reads the **financial statements that Finnish companies file digitally** with the
Finnish Trade Register (PRH), from its open data service (`avoindata.prh.fi`, CC BY 4.0). No
account or key is needed.

!!! note "Always say it is Finnish"
    Like every national number other than a French SIREN, a Finnish Business ID (Y-tunnus,
    `0681365-1`) is never guessed: write `FI:` before it, or pass `country="FI"` /
    `--country FI`. The check digit is verified, so a typo is caught at once.

## What is covered

- The **statutory accounts of the company itself** (Finnish Accounting Act): income statement
  and balance sheet, from 2021 (the first statements filed digitally).
- Only statements **filed digitally** (iXBRL) are published as data: in practice the accounts
  of small and medium-sized companies, about 10,000 statements for 2024 and 12,000 for 2025. Large groups still file PDF reports and are not in the data; listed
  companies are covered by their [ESEF reports](python-api.md), by name.
- No cash flow statement: the open data holds none.

## Python

```python
from eurofin import FinnishCompany

sykli = FinnishCompany("0681365-1")  # Suomen ympäristöopisto SYKLI Oy
sykli.financials().income_statement()
sykli.financials().balance_sheet()
sykli.facts("revenue")  # every digitally filed year
```

`compare(["FI:0681365-1", "DK:38635212"], "operating_margin")` works too.

## Command line

```powershell
eurofin show FI:0681365-1 -s all
eurofin show 0681365-1 --country FI --statement balance
eurofin history FI:0681365-1 revenue
eurofin items --source fi   # the accounting codes behind each line item
```

## Find a Business ID

With eurofin (the business information system YTJ, no account needed):

```powershell
eurofin search sykli --source fi
```

or on [tietopalvelu.ytj.fi](https://tietopalvelu.ytj.fi).

## Good to know

- Each line of a Finnish statement is an **accounting code** of the official SBR code list
  (`fi_MC:x673` is *liikevaihto*, revenue). eurofin names each value by its code and keeps its
  unit, decimals and period; `eurofin items --source fi` lists the codes behind every item.
- **Signs.** Statements come in two conventions: most statements registered until 2025 give
  expenses as negative amounts, most registered from 2026 give them as positive costs. eurofin
  reads the convention from each statement's own subtotals (revenue less expenses must give
  the operating profit) and always shows expenses negative. The details keep the value as
  reported (`xbrl_value`) and the sign applied. When the subtotals cannot tell, expense lines
  are left empty and `fin.check()` says so: a sign is never guessed.
- `profit_before_appropriations_and_tax` is not IFRS profit before tax: Finnish appropriations
  (change in depreciation difference, group contributions) come after it.
- `total_liabilities` is *vieras pääoma*, without provisions and accumulated appropriations,
  which have their own lines.

## How the figures were checked

The fixtures of the test suite are the statements of Suomen ympäristöopisto SYKLI Oy for 2023
to 2025 (2025 in the "positive costs" convention). Revenue and operating profit match the
figures published independently by Asiakastieto, and every year adds up. Across 414 sampled
statements for 2024 and 2025, the detected convention makes the operating profit, profit
before taxes and balance sheet totals add up wherever the lines are reported.
