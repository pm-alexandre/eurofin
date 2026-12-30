# MCP server

eurofin ships an [MCP](https://modelcontextprotocol.io) server so that AI assistants such as
Claude Desktop can look up company financials and cite their XBRL source.

## Tools

| Tool | What it does |
|------|--------------|
| `find_company(name, sources?, limit)` | Search every source at once (listed companies and the national registries except Romania; the UK and Denmark with credentials): each match with the id to pass to the other tools |
| `search_company(name, country?, source)` | Find companies: LEI (`esef`), SIREN (`inpi`), Danish CVR (`dk`, needs CVR register credentials), Finnish Business ID (`fi`), Latvian registration number (`lv`), Estonian registry code (`ee`), Slovak IČO (`sk`)... |
| `get_statement(company, statement, years, start_year, end_year, full)` | Income statement, balance sheet or cash flow, with the XBRL concept of every line; `full=true` returns every line as published (label, depth, headings) |
| `compare_companies(companies, metric, years, start_year, end_year, growth)` | One metric across several companies; `growth=true` adds the change between the first and last year, as an amount and a fraction |
| `get_ratios(company, years, start_year, end_year)` | Margins, returns, financial structure and cash flow ratios, each with its formula |
| `get_history(company, metric, start_year, end_year)` | One line item over every annual report available, with the filing, concept and period of each value |
| `screen_companies(country, metric, year?, top, consolidated, ascending, since?)` | Every Estonian, Latvian or Romanian company, listed or not, ranked by one figure ("the largest companies in Estonia"), or by its growth since a year |
| `latest_filings(country?, year?, limit)` | The reports most recently added to filings.xbrl.org, with each company's LEI |
| `get_report_notes(company, topic?, year?, search_text, max_chars)` | Listed companies: the notes to the accounts of an annual report as text (list them, or read the note on a topic such as `"income tax"`) |
| `query_facts(company, search?, year?, breakdowns?, comparatives, limit)` | Every figure an XBRL report tags (listed, Danish, Finnish companies), filtered by concept name: extension concepts, segment and equity breakdowns, details of notes |
| `get_company_info(company)` | Listed companies: legal form, registered office, activities, parent and a link to the latest annual report |
| `list_countries()` | Country codes (ISO 3166-1 alpha-2), whether listed groups are covered, and how to write a registry number for any other company |
| `list_line_items(source)` | Available metrics and their IFRS concepts (`esef`), French cerfa lines (`inpi`), Danish GAAP concepts (`dk`) Finnish accounting codes (`fi`), Slovak form rows (`sk`), Latvian data columns (`lv`), Estonian elements (`ee`), Belgian heading codes (`be`) or Luxembourg eCDF lines (`lu`) |

A company is a name, ticker, LEI, French SIREN, Danish CVR number written `"DK:38635212"`,
Finnish Business ID written `"FI:0681365-1"`, Slovak IČO written `"SK:00681300"`, Latvian
registration number written `"LV:40003032949"`, Estonian registry code written `"EE:10238429"` or
UK company number written `"GB:02897158"` (the server then needs `CH_API_KEY`).
Romanian fiscal code written `"RO:160796"`, Norwegian organisation number written
`"NO:923609016"`, Belgian enterprise number written `"BE:0403170701"` or Luxembourg RCS number
written `"LU:B10807"`. From version 0.8.0, a name works after the prefix too (`"LV:lidl"`), except
for Romania.
Amounts are returned in full currency units. A missing or `null` value means the company
does not report that item: the server tells the assistant never to guess it.

## Claude Code

With [uv](https://docs.astral.sh/uv/) and Python 3.12 or later installed, add the eurofin plugin:

```
/plugin marketplace add pm-alexandre/eurofin
```

```
/plugin install eurofin@eurofin
```

It contains the MCP server and a skill that tells Claude which tool to use and how to report
missing figures.

## Claude Desktop

Install [uv](https://docs.astral.sh/uv/), then add this to Claude Desktop's configuration file
(`claude_desktop_config.json`):

```json
{
  "mcpServers": {
    "eurofin": {
      "command": "uvx",
      "args": ["eurofin", "mcp"]
    }
  }
}
```

The first start downloads eurofin and can take a minute or more. To avoid that wait, run
`uvx eurofin --version` once in a terminal before.

Restart Claude Desktop, then ask for example: *"Compare Vinci, Inditex and Stellantis revenue
over the last three years."*

## Other clients

The server speaks MCP over stdio: start it with `uvx eurofin mcp`, or `eurofin mcp`
if you installed it with pip.
