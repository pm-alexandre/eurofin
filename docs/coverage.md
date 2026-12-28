# Countries and sources

Listed groups across the EU, and unlisted companies from 11 national registries.

Write the country before the registry number (`DK:54562519`), or search by name with
`eurofin find NAME`: it looks in every source at once. Country codes are ISO 3166-1 alpha-2
(`UK` and `EL` work too); `eurofin countries` lists them with the number format of each
registry, and `eurofin countries lu` shows how to look up a Luxembourg company.

| Companies | Look up by | Accounts | Years | Try it | Details |
|---|---|---|---|---|---|
| EU-listed groups (ESEF) | name, ticker, LEI | consolidated IFRS, full statements | 2020 onwards | `eurofin show inditex` | [Python API](python-api.md) |
| France, every company | SIREN or name | statutory (French GAAP); group accounts when filed | 2017 onwards | `eurofin show 552081317` | [setup (free INPI account)](french-companies.md) |
| United Kingdom, every company | `GB:` company number or name | UK GAAP accounts filed as iXBRL, company or group | 2010s onwards | `eurofin show GB:02897158 -s all` | [setup (free API key)](uk-companies.md) |
| Denmark, every company | `DK:` CVR | company or group (Danish GAAP or IFRS) | about 2013 onwards | `eurofin show DK:54562519` (LEGO) | [details](danish-companies.md) |
| Norway, every company | `NO:` organisation number or name | company or group | last 3 years filed | `eurofin show NO:923609016 --consolidated` (Equinor) | [details](norwegian-companies.md) |
| Belgium, every company | `BE:` enterprise number or name | statutory (Belgian GAAP) | filed from 2022 | `eurofin show BE:0403170701` (Electrabel) | [details](belgian-companies.md) |
| Luxembourg, every company | `LU:` RCS number or name | statutory (Luxembourg GAAP) | 2012 onwards | `eurofin show LU:B10807` (RTL Group) | [details](luxembourg-companies.md) |
| Finland | `FI:` Business ID or name | statutory, statements filed digitally | 2021 onwards | `eurofin show FI:0681365-1` | [details](finnish-companies.md) |
| Estonia, every company | `EE:` registry code or name | key figures, company or group | 2019 onwards | `eurofin screen EE -n 20` | [details](estonian-companies.md) |
| Latvia, every company | `LV:` registration number or name | company or group | 2006 onwards | `eurofin show LV:40003032949` (Latvenergo) | [details](latvian-companies.md) |
| Slovakia, every company | `SK:` IČO | statutory (Slovak GAAP forms) | 2014 onwards | `eurofin show SK:00681300` | [details](slovak-companies.md) |
| Romania, every company | `RO:` fiscal code (CUI) | key figures of the company's accounts | 2019 onwards | `eurofin show RO:160796` (Dacia) | [details](romanian-companies.md) |

**Group or company?** A name or ticker gives a listed group's **consolidated** accounts
(IFRS); a registry number gives the accounts of **one legal entity** (local GAAP), unless
you ask for the group's with `--consolidated` where the registry has them. For a listed group
they differ: in 2024 Michelin's parent company (SIREN 855200887) made €1.2bn net income, the
group €1.9bn. `eurofin compare michelin 855200887 -m net_income` shows both rows and warns
that they are not like for like.

Luxembourg's first look-up downloads the yearly open-data files it needs once (about 250 MB
each, kept as 20 MB). Why each registry was chosen, and why Spain, Italy, Germany and others
are covered for their listed groups only: [other registries](registries.md).
Sources include the National Bank of Belgium and STATEC – Centrale des bilans (CC BY 4.0); each
country's page gives its source and licence.
