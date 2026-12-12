# Command line

After `uv sync`, the `eurofin` command is available through `uv run eurofin` (or directly
once the virtual environment is activated).

## Show a company

```bash
eurofin show vinci                          # income statement, last 3 years
eurofin show vinci --statement balance      # income | balance | cash-flow | all
eurofin show eiffage --years 5
eurofin show vinci -s all -o vinci.xlsx     # save the three statements to Excel
eurofin show vinci -o vinci_income.csv      # .csv, .xlsx or .json
```

## Compare companies

```bash
eurofin compare vinci bouygues eiffage --metric revenue
eurofin compare vinci bouygues --metric net_income_attributable_to_parent --years 5 -o cmp.xlsx
```

## Other commands

```bash
eurofin check lvmh                  # check the published data (exit code 3 if inconsistent)
eurofin search total                # find companies and their LEI
eurofin search total --country FR
eurofin items                       # list metrics and the IFRS concepts behind them
eurofin items --statement balance
eurofin mcp                         # start the MCP server (see "MCP server")
eurofin --version
eurofin -v show vinci               # with progress logs
```

## Exit codes

| Code | Meaning |
|------|---------|
| 0 | Success |
| 1 | Bad input: unknown company or metric, ambiguous name, unsupported file format |
| 2 | Network error reaching filings.xbrl.org |
| 3 | `eurofin check` found inconsistencies in the published data |
