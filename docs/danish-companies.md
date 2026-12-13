# Danish companies (CVR)

eurofin reads the **annual reports of Danish companies**, listed or not, from the reports filed
with the Danish Business Authority (Erhvervsstyrelsen): consolidated IFRS accounts of groups
such as LEGO, consolidated Danish GAAP accounts, or the accounts of the company itself. No
account or key is needed.

!!! note "Always say it is Danish"
    A Danish company number (CVR) has 8 digits, like British and Dutch company numbers, so
    eurofin never guesses: write `DK:` before it, or pass `country="DK"` / `--country DK`.
    A bare 9- or 14-digit number keeps meaning a French SIREN or SIRET.

## Python

```python
from eurofin import DanishCompany

lego = DanishCompany("54562519")  # LEGO A/S: unlisted, consolidated IFRS
lego.financials().income_statement()

konica = DanishCompany("38635212")  # Konica Minolta Business Solutions Denmark a/s
konica.financials(years=3).balance_sheet()
konica.facts("revenue")  # every year since the first machine-readable report (~2013)
```

`compare(["DK:54562519", "Vinci"], "net_margin")` works too.

## Command line

```powershell
eurofin show DK:54562519 -s all
eurofin show 38635212 --country DK --statement balance
eurofin history DK:38635212 revenue
eurofin items --source dk   # the Danish GAAP concepts behind each line item
```

## Find a CVR number

On [datacvr.virk.dk](https://datacvr.virk.dk), or with eurofin:

```powershell
eurofin search lego --source dk
```

Name search reads the CVR register, whose system-to-system access needs free credentials from
the Danish Business Authority: e-mail cvrselvbetjening@erst.dk (subject "CVR API access"), then
set them once (PowerShell, the password is not shown or kept in the history):

```powershell
[Environment]::SetEnvironmentVariable("CVR_USERNAME", "your-user-name", "User")
$p = Read-Host "CVR password" -AsSecureString; [Environment]::SetEnvironmentVariable("CVR_PASSWORD", [Net.NetworkCredential]::new("", $p).Password, "User"); Remove-Variable p
```

Everything else (statements, history, ratios) works by CVR number without any account.

## Which accounts

eurofin picks the accounts from the latest report, and says which ones it shows
(`Accounts: ...` on the command line, `fin.basis` in Python, `accounts` in MCP results):

| The latest report has | You get | Line items |
|---|---|---|
| an IFRS instance (ESEF format): groups under IFRS, listed or not (LEGO, Danfoss, Novo Nordisk...) | **consolidated IFRS** accounts | the IFRS items of listed companies (`eurofin items`) |
| group figures in its Danish GAAP report (`cmn:ConsolidatedMember`) | **consolidated Danish GAAP** accounts | Danish GAAP items (`eurofin items --source dk`) |
| neither | the **statutory** accounts of the company itself | Danish GAAP items |

Choose with `financials(accounts="consolidated")` or `accounts="statutory"` (the parent
company alone). The same basis is used for every year so that years compare; a year whose
report does not have it is `NaN`, and `fin.check()` says why. Most IFRS groups have filed
ESEF instances since 2022 (LEGO: 2022 onwards).

## Good to know

- Each value keeps its XBRL concept (`ifrs-full:Revenue`, `fsa:Assets`...), unit and period.
- Danish GAAP reports give expenses as positive amounts; eurofin shows them negative, like
  every other source.
- `gross_result` is the Danish *bruttofortjeneste*: revenue minus cost of sales **and other
  external expenses**, plus other operating income. It is not IFRS gross profit, so Danish GAAP
  accounts have no gross margin ratio. Small companies may publish it without revenue.
- Cash flow statements: small and medium-sized companies may leave them out (the table is then
  empty); outflows are reported positive in Danish GAAP reports and shown negative.
- Reports before about 2013 are scanned images: no figures.

The figures were checked by hand against the published reports of LEGO (2024, IFRS), Iver C.
Weilbach Holding (2025/26, Danish GAAP group) and Konica Minolta Business Solutions Denmark
(2022/23, company accounts). The Danish Business Authority's services only answer over plain
HTTP; the data is public.
