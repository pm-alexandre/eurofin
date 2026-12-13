# French companies (INPI)

Besides EU-listed groups, eurofin reads the **annual accounts of any French company**, listed or
not, from the accounts filed with the commercial courts and keyed in by INPI ("bilans saisis").

!!! note "Statutory accounts, not group accounts"
    These are the accounts of one legal entity under French GAAP (plan comptable général), not
    the consolidated IFRS accounts of a group. For a listed group such as Michelin, the INPI
    figures are those of the holding company; use `Company` for the group.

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
- **Accounts filed before 2017**, consolidated, bank and insurance accounts, and **cash flow** (French
  statutory accounts have no cash flow statement).

INPI's licence asks re-users not to download data in bulk and to respect personal data: eurofin
fetches one company at a time, on demand.
