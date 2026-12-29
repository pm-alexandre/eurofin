# Slovak companies (IČO)

eurofin reads the **financial statements every Slovak company files** with the Register of
Financial Statements (Register účtovných závierok, RÚZ), through its open API
(`registeruz.sk`, CC0). No account or key is needed.

!!! note "Always say it is Slovak"
    Like every national number other than a French SIREN, a Slovak company number (IČO,
    8 digits: `00681300`) is never guessed: write `SK:` before it, or pass `country="SK"` /
    `--country SK`. Leading zeros may be left out (`SK:681300`).

## What is covered

- The **statutory accounts of the company itself** under Slovak GAAP: income statement and
  balance sheet, from fiscal year 2014, read from the forms companies file: the standard form
  (*Úč POD*) and the micro-entity form (*Úč MUJ*, fewer lines).
- **Not covered: companies reporting under IFRS.** They file their statements as PDF documents,
  which the register does not publish as data. This includes most large companies (ESET,
  Kaufland, Volkswagen Slovakia, Slovnaft): their years have no figures, and `fin.check()` says
  so. Listed groups are covered by their [ESEF reports](python-api.md), by name.
- No cash flow statement: the forms have none.
- When a year was filed twice (a corrected filing), the latest filing is used.

## Python

```python
from eurofin import SlovakCompany

olo = SlovakCompany("00681300")  # Odvoz a likvidácia odpadu a.s. (OLO, Bratislava)
olo.financials().income_statement()
olo.financials().balance_sheet()
olo.facts("net_income")  # every year filed since 2014
```

`compare(["SK:00681300", "SK:00153052"], "operating_margin")` works too.

## Command line

```powershell
eurofin show SK:00681300 -s all
eurofin show 00681300 --country SK --statement balance
eurofin history SK:00681300 revenue
eurofin items --source sk   # the form rows behind each line item
```

## Find an IČO

From version 0.8.0, a name works too: `eurofin show SK:martinus`, or
`eurofin search lidl --source sk` to list the matches. Names come from the register of legal
persons (RPO) of the Statistical Office of the Slovak Republic (CC BY 4.0), because the register of
financial statements has no name search. Only current names of companies in the trade register are
matched.

## Good to know

- Each value comes from one or more **rows of the form**: `ruz:V061` is row 61 of the income
  statement (*výkaz ziskov a strát*), `ruz:A001` row 1 of the assets, `ruz:P079` row 79 of
  equity and liabilities. `details` keeps them, with the period and the unit (euros).
  `eurofin items --source sk` lists the rows of both forms.
- **Signs.** The forms give expenses as positive costs; eurofin shows them negative, and the
  details keep the value as filed (`xbrl_value`) and the sign applied.
- As on the paper form, a blank cell counts as nil in a sum (provisions are long term plus
  short term); a value is `NaN` only when none of its cells is filled in.
- `revenue` is the *net turnover* line of the standard form. The micro-entity form has no such
  line: revenue is there the sales of goods plus the sales of own products and services.
- `total_liabilities` is *záväzky* (B.): provisions and bank loans included, accruals and
  deferred income (C.) excluded.

## How the figures were checked

The test fixtures are the statements of OLO a.s. for 2023 to 2025. Revenue, profit before tax,
net profit and equity for 2025 match the notes to the financial statements that the company
filed (a separate PDF document), and the 2024 revenue matches the prior-year column of those
notes, which is the figure of the corrected 2024 filing. Every year adds up (`check()`).
