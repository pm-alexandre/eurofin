# Danish companies (CVR)

eurofin reads the **annual reports of Danish companies**, listed or not, from the reports filed
with the Danish Business Authority (Erhvervsstyrelsen). No account or key is needed.

!!! note "Always say it is Danish"
    A Danish company number (CVR) has 8 digits, like British and Dutch company numbers, so
    eurofin never guesses: write `DK:` before it, or pass `country="DK"` / `--country DK`.
    A bare 9- or 14-digit number keeps meaning a French SIREN or SIRET.

## Python

```python
from eurofin import DanishCompany

konica = DanishCompany("38635212")  # Konica Minolta Business Solutions Denmark a/s
konica.financials(years=3).income_statement()
konica.facts("revenue")  # every year since the first machine-readable report (~2013)
```

`Company`-style lookups work too: `compare(["DK:38635212", "Vinci"], "net_margin")`.

## Command line

```powershell
eurofin show DK:38635212
eurofin show 38635212 --country DK --statement balance
eurofin history DK:38635212 revenue
eurofin items --source dk   # the Danish GAAP concepts behind each line item
```

Find a company's CVR number on [datacvr.virk.dk](https://datacvr.virk.dk): eurofin has no
name search for Danish companies yet.

## What you get

- The **statutory accounts of the company itself** under the Danish Financial Statements Act
  (Danish GAAP), each value with its XBRL concept (`fsa:Revenue`, `fsa:Assets`...), unit and
  period. Group (consolidated) figures, tagged with a dimension in the same report, are not
  used.
- Expenses are reported positive in Danish reports; eurofin shows them negative, like every
  other source.
- `gross_result` is the Danish *bruttofortjeneste*: revenue minus cost of sales **and other
  external expenses**, plus other operating income. It is not IFRS gross profit, so there is
  no gross margin ratio. Small companies may publish it without revenue.
- No cash flow statement yet.

!!! warning "What is not covered"
    - **Large unlisted groups reporting under IFRS** (LEGO, for example) file an XBRL report
      without their statements: eurofin finds no figures and returns `NaN`.
    - **Listed companies** (Novo Nordisk, Maersk...) are better read from their ESEF report:
      `Company("Novo Nordisk")`.
    - Reports before about 2013 are scanned images.

The figures were checked by hand against the published 2022/23 annual report of Konica Minolta
Business Solutions Denmark. The Danish Business Authority's services only answer over plain
HTTP; the data is public.
