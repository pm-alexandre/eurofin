# Other countries' company registries (research)

eurofin covers French unlisted companies through INPI, looked up by SIREN. This page records
what the other large European registries offer for the same job, annual accounts of listed and
unlisted companies looked up by national company number, and how such lookups would fit
eurofin's syntax. It is a research note (December 2026), not a description of shipped
features.

!!! warning "Verify before building"
    Facts marked **verified** were checked by calling the service on 13 December 2026. The
    others come from official pages or secondary sources quoted in the [sources](#sources)
    and must be re-checked against the registry's own terms before writing a client.

## The EU High-Value Datasets regulation

[Commission Implementing Regulation (EU) 2023/138](https://eur-lex.europa.eu/eli/reg_impl/2023/138/oj)
has applied in all Member States since 9 June 2024. Its "companies and company ownership"
category obliges business registers to publish, **free of charge, under CC BY 4.0 or a more
permissive licence, through an API and as bulk downloads**, basic company data: name, status,
registration date, address, legal form, registration number and activity. It also lists
"company documents and accounts", but the obligation there is lighter and implemented unevenly:
some registries publish only a list of filed documents, others the accounts themselves.

What this means in practice:

- Every EU register now has a free API for **company identity** (useful for name search).
- **Accounts** are free and structured only where the register chose to go further: Denmark,
  Finland, Sweden, the Netherlands, Belgium (with registration).
- Norway (EEA) and the UK are outside the regulation; both publish open data anyway.

## Comparison

| Country | Registry | Free official API | Accounts format | Account / licence / limits | Number format |
|---|---|---|---|---|---|
| UK | Companies House | Yes (REST API) | iXBRL for ~75% of accounts (electronic filings), PDF for the rest | Free API key (account needed); 600 requests / 5 min; free daily bulk iXBRL zips (rolling 7 days) and monthly archives; Crown copyright, re-use allowed | 8 characters: `01234567`, or 2-letter prefix + 6 digits (`SC123456`, `NI…`, `OC…`) |
| Germany | Unternehmensregister / Handelsregister | No | Accounts published as HTML/PDF on unternehmensregister.de; no open structured feed | Free to view since 2022, no API; handelsregister.de terms limit use to 60 queries/hour; automated bulk access not allowed | No national number: court + register + number (`HRB 12345, Amtsgericht München`) |
| Italy | Registro Imprese (InfoCamere) | No (paid channels) | XBRL is mandatory for filed accounts | Accounts sold per document (registroimprese.it) or via paid InfoCamere services. The high-value-dataset portal (hvdataset.infocamere.it, CC BY 4.0, **checked December 2026**) gives only basic company attributes (name, address, legal form, VAT number, LEI); its "company documents and accounts" part is still under study | Codice fiscale / partita IVA: 11 digits; REA: province + number (`MI-1234567`) |
| Spain | Registro Mercantil (Colegio de Registradores) | No (paid) | Filed in the official digital format (XBRL-based PGC models) | Paid per document; the registrars' open data portal (opendata.registradores.org, **checked December 2026**) has statistics only (filings counted by province), and its API rejects automated requests | NIF: letter + 8 characters (`A28015865`) |
| Portugal | Registo Comercial (IRN), accounts filed through the IES return | No (paid) | IES filed electronically | Accounts sold per document (Portal da Justiça); dados.gov.pt and dados.justica.gov.pt have statistics only; Banco de Portugal's Central Balance Sheet microdata are for accredited researchers (**checked December 2026**) | NIPC: 9 digits |
| Netherlands | KVK | Yes: "Open Dataset Jaarrekeningen" (HVD) | Structured figures from SBR (XBRL) filings; bulk XML | Free, CC BY 4.0, no key; API limited to 1 request/minute per IP **and 150 per 5 minutes for all users together**: every probe (December 2026, over several minutes) got HTTP 429. Bulk files (~1.5 GB) are **anonymised** (no KVK number, no name), and values carry no currency or precision; other KVK APIs are paid (€6.40/month + €0.02/call) | KVK number: 8 digits |
| Belgium (implemented, see [Belgian companies](belgian-companies.md)) | NBB Central Balance Sheet Office | Yes: the public consultation service `consult.cbso.nbb.be` (JSON lists, CSV of every structured filing, **verified**, no key); "CBSO Web Services – Authentic Data" needs an approved developer-portal account | XBRL for ~99% of standard filings, PDF, CSV (structured filings on the current platform, from 2022) | No account for consultation; free reuse citing the NBB as source; group accounts PDF only | Enterprise number: 10 digits (`0403.170.701`), modulus-97 check (`BE:` prefix) |
| Luxembourg (implemented, see [Luxembourg companies](luxembourg-companies.md)) | LBR (RCS) + STATEC Centrale des bilans | Bulk only: data.public.lu (quarterly XML, and one high-value-dataset JSON file per year of filing, **verified**) | Every line of the eCDF forms (balance sheet, and income statement unless kept confidential), current and previous year, from 2012; group and IFRS accounts not included | No account; CC BY 4.0; files of 150-800 MB (XML) or ~250 MB (JSON); late filings missing from the yearly JSON files | RCS number: a letter and up to 6 digits (`B10807`; `LU:` prefix) |
| Denmark | Erhvervsstyrelsen (CVR / offentliggørelser) | Yes: `distribution.virk.dk/offentliggoerelser` (Elasticsearch) | XBRL XML and iXBRL (`application/xml`, `application/xhtml+xml`) for recent years, ESEF for listed companies, TIFF/PDF for old filings | **Verified: no account, no key** for filed reports; the CVR company register (names) needs a free registration (**verified**: HTTP 401 without credentials); public data free to re-use | CVR: 8 digits, modulus-11 check |
| Norway (implemented, see [Norwegian companies](norwegian-companies.md)) | Brønnøysundregistrene (Regnskapsregisteret) | Yes: `data.brreg.no/regnskapsregisteret` (JSON, **verified**, no key) | JSON key figures (income statement and balance sheet), company and group, **last three years filed** | No account; NLOD licence; returns an error for banks and insurers. Enhetsregisteret (names) is open (**verified**) | Organisasjonsnummer: **9 digits**, modulus-11 check (clashes with SIREN: `NO:` prefix) |
| Sweden | Bolagsverket | Yes: "Värdefulla datamängder" API (HVD) | iXBRL for digitally filed annual reports (since ~2020); paper filings as images | Free, but needs an OAuth2 client registered on Bolagsverket's API portal; per-document fees still apply on other channels | Organisationsnummer: 10 digits (`556012-5790`) |
| Finland | PRH (Patent and Registration Office) | Yes: `avoindata.prh.fi` open data, including an XBRL financials API | XBRL instances built from the filed iXBRL statements (one accounting code per line), listed in JSON; only digitally filed statements (PDF filings are not covered) | **Verified: no account**; CC BY 4.0; updated daily | Business ID (Y-tunnus): 7 digits + hyphen + check digit (`0112038-9`) |
| Slovakia | Register účtovných závierok (RÚZ, Ministry of Finance) | Yes: `registeruz.sk/cruz-public/api` (JSON) | Cells of the Slovak GAAP forms (standard and micro-entity, from 2014) as data; IFRS statements as PDF only | **Verified: no account, no key**; CC0; no stated rate limit; no name search in the API | IČO: 8 digits (`00681300`) |
| Latvia | Uzņēmumu reģistrs (Register of Enterprises), open data on data.gov.lv | Yes: CKAN DataStore API (`datastore_search`, JSON, server-side filters) | Normalised balance sheet, income statement and cash flow columns of every annual report since 2006, company and consolidated | **Verified: no account, no key**; CC0; name search in the register dataset | Registration number: 11 digits (`40003032949`) |
| Estonia | e-Business Register (RIK) | Bulk CSV only without a contract; per-company XML/REST services need a signed agreement | Key figures of every report since 2019 (about 15 lines: revenue, staff costs, operating profit, net profit, assets, equity, liabilities), company and group; one 24 MB file per year | **Verified: no account**; CC BY 4.0; per-company API: contract, 50,000 queries a day | Registry code: 8 digits (`10238429`) |
| Lithuania | Registrų centras, open data on `get.data.gov.lt` | Yes: Spinta API (JSON), filterable by entity | **Verified**: only revenue, profit before tax and net profit (income statement) and a few balance sheet totals per report | No account; a filtered query took about 60 seconds (December 2026) | Company code: 9 digits (clashes with SIREN) |
| Romania (implemented, see [Romanian companies](romanian-companies.md)) | ANAF (tax administration) + data.gov.ro | Yes: `webservicesp.anaf.ro/bilant` (**verified**, no key) | About 20 indicators of every company's filed accounts (fiscal years from 2019 through the service; yearly bulk files from 2008) | Free, CC BY 4.0 (data.gov.ro); ANAF asks for at most one request per second | CUI: 2 to 10 digits with a check digit, optionally prefixed `RO` (`160796`) |
| Poland | KRS (Ministry of Justice) + RDF | Partly: `api-krs.ms.gov.pl` (register extract, **verified** open) | Financial statements in the Ministry of Finance XML schema (ESEF iXBRL for IFRS filers), downloadable from the RDF portal | KRS extract API open, no key; no documented public API for financial statements (RDF portal only) | KRS: 10 digits (`0000019193`); NIP 10 digits; REGON 9 or 14 digits (clashes with SIREN / SIRET) |

## Recommended order of implementation

Ranked by value for eurofin users divided by effort and legal friction:

1. **Denmark** (implemented, see [Danish companies](danish-companies.md)): the only registry that serves full machine-readable accounts (XBRL) for
   listed *and* unlisted companies, over many years, with no account. One query by CVR returns
   every filed report with document links. Work: parse Danish GAAP XBRL (the Erhvervsstyrelsen
   taxonomy, not IFRS), map ~30 line items, filter `AARSRAPPORT` documents. Lookup by number
   works without an account; name search would need the CVR register (free registration).
2. **United Kingdom** (implemented, see [UK companies](uk-companies.md)): by far the largest
   population of accounts (millions of companies, iXBRL). Needs a free API key (the user must
   create a Companies House account); eurofin reads the iXBRL figures itself.
3. **Finland** (implemented, see [Finnish companies](finnish-companies.md)): open, no
   account, CC BY 4.0; smaller market and partial coverage (digitally filed statements only,
   mostly small and medium-sized companies, from 2021). The data is XBRL with one accounting
   code per line; two sign conventions coexist, read from each statement's subtotals.
4. **Netherlands** (tried, not feasible today): the bulk open dataset is anonymised, so a
   company cannot be found by its KVK number; the per-company API is saturated by its shared
   limit of 150 requests per 5 minutes (HTTP 429 on every try); amounts come without currency
   or precision. Revisit if KVK lifts the limit or publishes identified data.
5. **Sweden**: free HVD API with iXBRL annual reports, but needs an OAuth client
   registration.
6. **Slovakia** (implemented, see [Slovak companies](slovak-companies.md)): every
   company's statutory accounts as form cells, open (CC0), no account; companies reporting under
   IFRS (most large ones) file PDFs only.
7. **Latvia** (implemented, see [Latvian companies](latvian-companies.md)): every annual
   report's main lines as open data, company and group accounts, with name search.
8. **Estonia** (implemented, see [Estonian companies](estonian-companies.md)): about 15 key
   figures of every company's report since 2019, company and group, from bulk files cached
   locally; full reports need a contract.
9. **Norway** (implemented, see [Norwegian companies](norwegian-companies.md)): open and simple,
   key figures of the last three years filed, company and group.
10. **Belgium** (implemented, see [Belgian companies](belgian-companies.md)): the authentic-data
   API needs an approved subscription, but the free consultation site serves every structured
   filing as CSV by heading code; company accounts only (group accounts are PDF).
11. **Luxembourg** (implemented, see [Luxembourg companies](luxembourg-companies.md)): every
   eCDF filing as open data, line by line, but only as large yearly files (downloaded once,
   reduced to about 20 MB a year).
12. **Lithuania**: only three income statement lines and a few totals, through an API too slow
   for interactive use (about a minute a query). Not implemented.

Not feasible today with free official data: **Germany, Italy, Spain, Portugal** (no open accounts data),
**Poland** (statements downloadable from a portal only, no documented API). Listed companies of
these countries are still covered through ESEF (filings.xbrl.org), except German issuers, whose
reports filings.xbrl.org does not collect.

## Lookup syntax design

### Constraints

Today `Company(query)` and the CLI accept a company name, a 20-character LEI or a ticker, and
`open_company` / the CLI send a **9-digit SIREN or 14-digit SIRET** to INPI. These must keep
working unchanged. National numbers overlap badly:

| Length | Formats |
|---|---|
| 8 digits | UK (`01234567`), Netherlands (KVK), Denmark (CVR), Slovakia (IČO) |
| 9 digits | **France (SIREN)**, Norway (orgnr), Poland (REGON) |
| 10 digits | Sweden, Belgium, Poland (KRS, NIP) |
| 11 digits | Latvia (registration number) |
| 14 digits | **France (SIRET)**, Poland (long REGON) |

A number alone therefore cannot say which country it belongs to (check digits do not help:
Danish and Norwegian numbers both use modulus 11, and some valid SIRENs pass it too).

### Rules

1. **A bare 9- or 14-digit number stays French** (SIREN/SIRET), forever. Names, LEIs and
   tickers resolve exactly as today.
2. **Any other national number needs an explicit country**, given one of two equivalent ways:
    - a keyword argument: `Company("24256790", country="DK")`;
    - a prefix, handy in the CLI and MCP tools: `"DK:24256790"`.
3. The prefix is an ISO 3166-1 alpha-2 code of a **supported registry**, followed by `:`, and
   the rest must match that country's number pattern (spaces, dots and hyphens allowed and
   removed). Anything else (`"AB:InBev"`, an unknown code) is not a prefix and goes to name
   search as today.
4. `"FR:552081317"` is accepted and means the same as `"552081317"`; `country="FR"` with a
   SIREN is a no-op.
5. If both a prefix and `country=` are given and disagree, raise `ValueError`.
6. `country=` with a **name** narrows the ESEF name search; since 0.8.0, when no listed company
   matches, that country's registry is searched. A prefix takes a name too (`LV:lidl`). With a
   string that matches the country's number pattern, it means "look up this number in that
   country's registry".
7. A bare number that is not a SIREN/SIRET (8 or 10 digits, `SC123456`, `0112038-9`…) keeps
   today's behaviour (name search), but when no company matches, the `CompanyNotFound`
   message suggests the explicit forms: *"8 digits: a UK, Dutch or Danish company number?
   Use `Company("DK:24256790")` or `country="DK"`"*.
8. Unambiguous formats (Finnish `NNNNNNN-N`, UK `SC123456`) are **still** not auto-detected:
   one rule for every country is easier to explain and never breaks when a new registry
   arrives.

### Shape of the code

```python
# eurofin/registries.py (sketch)
@dataclass(frozen=True)
class Registry:
    country: str  # "DK"
    name: str  # "Danish Business Authority (CVR)"
    pattern: re.Pattern[str]  # r"^\d{8}$" after removing spaces, dots, hyphens
    open: Callable[[str], NationalCompany]


REGISTRIES: dict[str, Registry] = {"FR": ..., "DK": ...}


def parse_national_id(query: str, country: str | None) -> tuple[Registry, str] | None:
    """("DK", "24256790") for "DK:24256790" or ("24256790", country="DK"); None otherwise."""
```

`open_company()` (used by `compare`, the CLI and the MCP server) checks
`parse_national_id` first, then SIREN, then falls back to `Company`. Each national company
class mirrors `FrenchCompany`: `.name`, `.annual_accounts()`, `.financials()` returning a
`Financials` with `accounts="statutory"`, so statements, ratios, `compare` and history work
unchanged. On the command line: `eurofin show DK:24256790`, or `eurofin show 24256790
--country DK`.

## Sources

- High-Value Datasets: [Regulation (EU) 2023/138](https://eur-lex.europa.eu/eli/reg_impl/2023/138/oj),
  [data.europa.eu: what has changed](https://data.europa.eu/en/news-events/news/high-value-datasets-what-has-changed-and-what-will-come-next)
- UK: [developer guidelines](https://developer.company-information.service.gov.uk/developer-guidelines),
  [rate limiting](https://developer-specs.company-information.service.gov.uk/guides/rateLimiting),
  [authentication](https://developer.company-information.service.gov.uk/authentication),
  [document API](https://developer-specs.company-information.service.gov.uk/document-api/reference),
  [accounts bulk data](https://download.companieshouse.gov.uk/en_accountsdata.html)
- Germany: [handelsregister (bundesAPI notes)](https://github.com/bundesAPI/handelsregister),
  [e-Justice: German business register](https://e-justice.europa.eu/pdf-export/2031_de)
- Italy: [Unioncamere guide to filing accounts, summary](https://www.fisco7.it/2025/05/deposito-bilanci-2025-la-guida-unioncamere/)
- Netherlands: [KVK Open Dataset Jaarrekeningen](https://developers.kvk.nl/documentation/open-dataset-jaarrekeningen-api),
  [KVK FAQ](https://developers.kvk.nl/faq),
  [data.overheid.nl entry](https://data.overheid.nl/en/dataset/kvk-handelsregister-open-dataset-jaarrekeningen)
- Belgium: [NBB CBSO](https://nbb.be/en/central-balance-sheet-office/about-central-balance-sheet-office),
  [technical information and taxonomy](https://nbb.be/en/technical-information-and-taxonomy)
- Denmark: `http://distribution.virk.dk/offentliggoerelser/_search?q=cvrNummer:24256790`
  (queried directly),
  [Erhvervsstyrelsen: XBRL taxonomy 2026](https://erhvervsstyrelsen.dk/aarsregnskabslov-taksonomi-2026-er-implementeret-og-klar-til-brug)
- Norway: [regnskapsregister-api](https://github.com/brreg/regnskapsregister-api),
  [data.norge.no: Regnskapsregisteret](https://data.norge.no/en/datasets/7c87f169-2520-4e56-ba2a-b7a3cc7de2e9/regnskapsregisteret),
  `https://data.brreg.no/enhetsregisteret/api/enheter/923609016` (queried directly)
- Sweden: [e-Justice: Swedish business register](https://e-justice.europa.eu/topics/registers-business-insolvency-land/business-registers-eu-countries/se_en),
  [SCB: värdefulla datamängder](https://www.scb.se/vara-tjanster/oppna-data/vardefulla-datamangder-hvd/)
- Finland: [PRH open data](https://avoindata.prh.fi/en),
  [what a digital financial statement is](https://www.prh.fi/en/companiesandorganisations/financial_statements/digital-financial-reporting/what.html)
- Poland: `https://api-krs.ms.gov.pl` (KRS API, queried directly),
  [e-Sprawozdania API description](https://www.podatki.gov.pl/media/d0rduxgq/esprawozdania_opisapi_v70.pdf)
