# French companies (INPI)

Besides EU-listed groups, eurofin reads the **annual accounts of any French company**, listed or
not, from the accounts filed with the commercial courts and keyed in by INPI ("bilans saisis").

!!! note "Statutory accounts, not group accounts"
    By default these are the accounts of one legal entity under French GAAP (plan comptable
    général), not the consolidated accounts of a group. For a listed group such as Michelin, the
    INPI figures are those of the holding company; use `Company` for the group, or
    `consolidated=True` for the group accounts filed with INPI (see
    [below](#consolidated-accounts-of-a-group)).

    The two can be far apart: in 2024 Michelin's parent company (SIREN 855200887) reported
    €1.2bn net income, the group €1.9bn. `compare()` records which kind each row is
    in `table.attrs["accounts"]`, and `eurofin compare` warns when a comparison mixes both.

## Set up access (free, once)

1. Create a free account on [data.inpi.fr](https://data.inpi.fr) and ask for API access to the
   company data ([how](https://data.inpi.fr/content/editorial/Acces_API_Entreprises)).
2. Store the credentials as environment variables. On Windows, in PowerShell (the password is
   typed without being shown or kept in the command history):

```powershell
[Environment]::SetEnvironmentVariable("INPI_USERNAME", "you@example.com", "User")
$p = Read-Host "INPI password" -AsSecureString; [Environment]::SetEnvironmentVariable("INPI_PASSWORD", [Net.NetworkCredential]::new("", $p).Password, "User"); Remove-Variable p
```

On macOS or Linux, add `export INPI_USERNAME=...` and `export INPI_PASSWORD=...` to your shell
profile. Open a new terminal afterwards. eurofin never logs, caches or prints the credentials.

## Python

```python
from eurofin import FrenchCompany

acme = FrenchCompany("552081317")  # SIREN (or SIRET)
acme = FrenchCompany("Ma Petite Entreprise")  # or a name: homonyms are listed with their SIREN

fin = acme.financials(start=2021, end=2024)
fin.income_statement()
fin.balance_sheet().to_excel("acme.xlsx", millions=True)
fin.check()  # confidential or unreadable accounts, 18-month years, inconsistencies...
acme.facts("revenue")  # one item over every year INPI holds (since 2017)
```

`compare()` accepts SIRENs too, and mixes listed and French companies for shared metrics such as
`revenue`, `operating_income`, `net_income`, `total_assets` or `total_equity`.

Name search ranks large companies (GE, ETI) by revenue before small homonyms: `"michelin"`
lists the Michelin group first. A small company is picked automatically only when its name
matches exactly and no large company matches. Sole traders are left out.

## Command line

The CLI shows small companies in thousands of euros or in euros, large ones in millions.
There is no cash flow statement in French statutory accounts: `--statement all` says so.


```bash
eurofin search "boulangerie dupont" --source inpi   # find the SIREN (largest companies first)
eurofin show 552081317                              # a SIREN uses INPI automatically
eurofin show "ma petite entreprise" --source inpi --from 2021 --copy
eurofin items --source inpi                         # metrics and their cerfa lines
```

## Consolidated accounts of a group

The parent company of a group also files the group's consolidated accounts, which INPI keys in
on a French consolidated form. This is the way to the group figures of an **unlisted** group,
which has no ESEF report:

```python
group = FrenchCompany("855200887").financials(start=2022, consolidated=True)
group.income_statement()  # revenue, operating income, net income and its group share...
group.check()  # read this: see the caveats below
FrenchCompany("855200887").facts("revenue", consolidated=True)
```

```bash
eurofin show 855200887 --consolidated
eurofin compare vinci 855200887 -m revenue --consolidated   # group against group
```

`--consolidated` (`consolidated=True` in Python and in the MCP tools) works with `show`,
`check`, `ratios`, `history` and `compare`. Listed companies are always consolidated; the
Danish and Finnish registries hold no group accounts.

| Item | Line of the consolidated form |
|------|------|
| `revenue` | FJ |
| `operating_revenue` | FR |
| `operating_income` | GG |
| `finance_income` / `finance_costs` | GP / GU |
| `financial_result` | GV |
| `exceptional_result` | HI |
| `net_income` | R6 (résultat net de l'ensemble consolidé) |
| `net_income_attributable_to_parent` | R8 (part du groupe) |
| `net_income_attributable_to_nci` | R7 (intérêts minoritaires) |
| `goodwill` | A1 or A2 (net) |
| `non_current_assets` / `current_assets` / `cash` | BJ / CJ / CF (net) |
| `total_assets` | CO (net) |
| `share_capital` | DA |
| `provisions` / `total_debts` | DR / EC |
| `total_equity_and_liabilities` | EE |

!!! warning "Read `check()` with these figures"
    Most groups prepare IFRS accounts, which INPI's keyers fit into the French form by hand.
    Compared with the ESEF reports of 19 listed groups (77 years), revenue, net income and
    total assets match exactly in 85 to 90% of the years, operating income in 70%. So:

    - **Equity and income tax are not given.** INPI keys in the equity line (DL) sometimes as
      the group share, sometimes as total equity, minorities included; and income tax with
      either sign. eurofin cannot tell which, so it leaves them out (the raw lines stay in
      `FrenchCompany.accounts()`).
    - **Some accounts are keyed in wrongly**, for instance the parent company's own balance
      sheet in place of the group's (Michelin 2023: total assets €14.0bn instead of €35.2bn).
      Others repeat the previous year's figures (Air Liquide 2023, Danone 2022), or are in
      the wrong unit. Each set of accounts also gives the previous year's figures: `check()`
      flags every year whose revenue, net income or total assets differ from the comparative
      in the next year's accounts, or equal the previous year's figures to the euro.
    - **Subtotals differ between groups**: "operating income" is the IFRS subtotal the keyer
      chose (Vinci 2024: €9.0bn "résultat opérationnel sur activité", not the €8.8bn operating
      income); the split between provisions and debts can change from one year to the next.

    For a listed group, prefer `Company` (ESEF): its figures come tagged by the group itself.

## Line items

| Item | Complete accounts (cerfa 2050-2053) | Simplified accounts (cerfa 2033) |
|------|------|------|
| `revenue` | FJ | 210 + 214 + 218 |
| `operating_revenue` | FR | 232 |
| `employee_expenses` | FY + FZ | 250 + 252 |
| `operating_income` | GG | 270 |
| `finance_income` / `finance_costs` | GP / GU | 280 / 294 |
| `financial_result` | GV | — |
| `exceptional_result` | HI | 290 − 300 |
| `employee_profit_sharing` | HJ | — |
| `income_tax` | HK | 306 |
| `net_income` | HN | 310 |
| `non_current_assets` | BJ (net) | 044 (net) |
| `current_assets` | CJ (net) | 096 (net) |
| `cash` | CF (net) | 084 (net) |
| `total_assets` | CO (net) | 110 (net) |
| `share_capital` | DA | 120 |
| `total_equity` | DL | 142 |
| `provisions` | DR | 154 |
| `total_debts` | EC | 176 |
| `total_equity_and_liabilities` | EE | 180 |

Expenses are shown negative. As on the paper form, a blank box counts as nil in a sum (many
companies report wages and social charges on one line); a value is `NaN` only when none of its
lines is filled in. On simplified forms, lines 209, 215 and 217 ("of which export") are already
included in 210, 214 and 218. `details` keeps the cerfa lines behind every value.

## What you will not get, and why

- **Confidential accounts.** Small companies may keep their accounts or their income statement
  confidential: the values are `NaN` and `check()` says so.
- **Accounts not keyed in.** INPI does not key in illegible, incomplete or summary-only
  documents: `check()` gives the reason.
- **Accounts filed before 2017**, bank and insurance accounts, and **cash flow** (French
  statutory accounts have no cash flow statement, and INPI keys in none from consolidated ones).

INPI's licence asks re-users not to download data in bulk and to respect personal data: eurofin
fetches one company at a time, on demand.
