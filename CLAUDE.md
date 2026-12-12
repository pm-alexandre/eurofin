# CLAUDE.md — eurofin

> "EdgarTools for Europe": European company financial statements in two lines of Python.

## What this project is

`eurofin` is a Python library, CLI and MCP server that returns clean financial
statements (income statement, balance sheet, cash flow) for:

1. **EU-listed companies** — from ESEF (XBRL) annual reports, via the public API
   of https://filings.xbrl.org (use the xBRL-JSON version of each filing).
2. **French companies** (v0.2+) — from INPI "bilans saisis" (API comptes annuels,
   requires a free data.inpi.fr account; credentials via env vars only).

Target user experience:

```python
from eurofin import Company

vinci = Company("Vinci")
vinci.financials().income_statement()  # pandas DataFrame, rows = items, cols = fiscal years
vinci.financials().balance_sheet().to_excel("vinci.xlsx")
```

```bash
eurofin show vinci --statement income
eurofin compare vinci bouygues eiffage --metric revenue
eurofin mcp   # start the MCP server
```

The project's success is measured by adoption (GitHub stars, PyPI downloads).
**Developer experience and correctness of numbers beat feature count.**

## Current scope (MVP, v0.1)

IN scope:
- filings.xbrl.org client: search company (name, LEI, country), list filings, download xBRL-JSON, disk cache
- Data model: `Company`, `Filing`, `Fact`, `Statement`
- Mapping of ~30 key IFRS concepts to simple snake_case names (`revenue`, `net_income`, `total_assets`, `net_debt`...)
- `income_statement()`, `balance_sheet()`, `cash_flow()` → `Statement` wrapping a DataFrame
- Exports: `.to_csv()`, `.to_excel()`, `.to_json()`, `.to_df()`
- Typer + Rich CLI
- MCP server (official Python SDK, FastMCP) with tools: `search_company`, `get_statement`, `compare_companies`

OUT of scope for now (do not implement unless asked): INPI, PDF/OCR extraction,
web UI, ratios, ESG/CSRD data, perfect normalisation of every concept.

## Stack & conventions

- Python >= 3.10, package managed with **uv**, `src/` layout, `pyproject.toml` only
- HTTP: `httpx` (sync client first; async later). Respect rate limits, set a clear User-Agent
- Models: `pydantic` v2 (or dataclasses for internal hot paths)
- Data: `pandas`; Excel export via `openpyxl`
- CLI: `typer` + `rich`
- MCP: `mcp` Python SDK (FastMCP)
- Cache: on-disk under `platformdirs.user_cache_dir("eurofin")`, keyed by filing id
- Lint/format: `ruff` (format + lint), types: `mypy --strict` on `src/`
- Tests: `pytest`, network calls recorded with `pytest-recording` (VCR cassettes in `tests/cassettes/`)
- Docstrings: Google style, every public function has one with an example
- Public API is re-exported from `eurofin/__init__.py`; everything else is private (`_module.py`)

## Layout

```
src/eurofin/
  __init__.py          # public API: Company, Filing, Statement
  company.py           # Company: lookup + access to filings/financials
  filing.py            # Filing: metadata + facts
  statements.py        # Statement builders and exporters
  concepts.py          # IFRS concept -> simple name mapping (single source of truth)
  sources/
    xbrl_filings.py    # filings.xbrl.org client
    inpi.py            # (v0.2) INPI client
  cache.py
  cli.py               # Typer app, entry point `eurofin`
  mcp_server.py        # MCP server
tests/
docs/                  # MkDocs Material
```

## Commands

```bash
uv sync --all-extras          # install
uv run pytest                 # tests (offline, uses cassettes)
uv run pytest --record-mode=once   # record new cassettes (network)
uv run ruff format . && uv run ruff check . --fix
uv run mypy src
uv run eurofin show vinci     # try the CLI
uv run mkdocs serve           # docs
```

Always run tests, ruff and mypy before saying a task is done.

## Financial data rules (critical)

Wrong numbers destroy the project's credibility. Always:
- Keep the **original XBRL concept name**, unit, period and decimals next to every value
- Apply the `decimals`/scale correctly; never guess units — store currency explicitly
- Handle sign conventions (expenses can be reported negative or positive) explicitly in `concepts.py`
- Distinguish duration facts (income/cash flow) from instant facts (balance sheet)
- Ignore dimensional facts (segments, etc.) for main statements unless explicitly asked
- When a concept is missing, return `NaN`, never a fabricated value or a silent fallback
- Company-specific extension concepts: keep them available in raw facts, don't map them silently
- Every new concept mapping needs a test against a real filing whose value was checked by hand
  against the published annual report

## Code style

- Small, readable functions; explicit is better than clever
- Clear error messages that tell the user what to do (e.g. `CompanyNotFound` lists close matches)
- No print in library code; use `logging`
- No secrets in code, tests or cassettes (filter auth headers in VCR config)
- Never commit downloaded filings or bulk data to the repo

## Git

- Branch per feature, conventional commits (`feat:`, `fix:`, `docs:`, `test:`, `chore:`)
- Keep `CHANGELOG.md` updated (Keep a Changelog format)
- Don't push or publish to PyPI unless explicitly asked

## README matters

The README is the product's storefront. Keep at the top: one-line pitch, demo GIF,
`pip install eurofin`, a 3-line example. Any user-facing change must update the README
and docs examples, and examples must actually run.
