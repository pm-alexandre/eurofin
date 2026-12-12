# Changelog

All notable changes to this project are documented in this file.
The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added
- `eurofin` command line (Typer + Rich): `show`, `compare`, `search`, `items`, `mcp`, `--version`;
  exports to CSV, Excel and JSON; clear errors and exit codes.
- MCP server (official MCP Python SDK 2.x, `MCPServer`) with tools `search_company`,
  `get_statement`, `compare_companies`, `list_line_items`.
- `eurofin.compare()` and `Financials.to_excel()` (three statements in one workbook).
- Documentation site (MkDocs Material) in `docs/`.
- GitHub Actions CI: ruff, mypy and offline tests on Python 3.10–3.13 (Linux) and 3.12 (Windows).
- Public API: `Company`, `Financials`, `Filing`, `Fact`, `Statement`.
- `Company(name_or_lei, country=None)`: case-insensitive name search, LEI lookup,
  helpful `CompanyNotFound` / `AmbiguousCompany` errors.
- `income_statement()`, `balance_sheet()`, `cash_flow()` with ~50 IFRS line items
  (`eurofin.concepts`), explicit sign conventions and full provenance in `Statement.details`.
- Exports: `to_df()`, `to_csv()`, `to_excel()` (statement + details sheets), `to_json()`.
- On-disk cache of downloaded filings; polite rate limiting and retries on transient errors.
- Offline tests on trimmed real filings (Vinci, Bouygues, Eiffage) and VCR cassettes.
- Project skeleton: uv, `src/` layout, ruff, mypy, pytest, MIT licence.
- Minimal filings.xbrl.org client (`eurofin.sources.xbrl_filings`): entity search,
  filing list, xBRL-JSON download, consolidated fact lookup.
- Prototype notebook: Vinci revenue and net income over 3 fiscal years.
