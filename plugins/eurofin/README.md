# eurofin plugin for Claude

Ask Claude for the accounts of European companies and get figures from official filings, with
their source. For example: *"Compare Vinci, Inditex and Stellantis revenue over the last three
years."*

## Install

You need [uv](https://docs.astral.sh/uv/) and Python 3.12 or later. In Claude Code:

```
/plugin marketplace add pm-alexandre/eurofin
```

```
/plugin install eurofin@eurofin
```

The first start downloads the Python packages and can take a minute.

## What it contains

- An MCP server with 13 tools that only look things up: find a company, get a statement, compare
  companies, compute ratios, read the notes of an annual report.
- A skill, `company-accounts`, that tells Claude how to use them and how to report missing figures.

## What runs on your computer

`server.py` starts the [eurofin](https://github.com/pm-alexandre/eurofin) Python package from PyPI,
at the versions pinned in `uv.lock`. It sends the company names and numbers you look up to the
official sources: filings.xbrl.org for listed groups, Wikidata for usual company names, and the
business register of the country for other companies. Reports are kept in a cache folder on your
computer. The plugin has no server of its own and collects nothing.

Listed groups and most registers need no account. These environment variables are optional:

| Variable | Needed for |
|---|---|
| `INPI_USERNAME`, `INPI_PASSWORD` | unlisted French companies (free INPI account) |
| `CH_API_KEY` | unlisted UK companies (free Companies House key) |
| `CVR_USERNAME`, `CVR_PASSWORD` | finding Danish companies by name (sent unencrypted: the register's address is plain HTTP) |

## Limits

Listed groups from Germany, Ireland and Bulgaria are missing, because the source has no reports for
them. A figure a company does not report stays empty.

MIT licence. Report a wrong figure on
[GitHub](https://github.com/pm-alexandre/eurofin/issues).
