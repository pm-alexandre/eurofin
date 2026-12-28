# How numbers are produced

Wrong numbers would make eurofin useless, so the rules are strict and explicit.

## Source

EU-listed companies publish their annual financial report in the ESEF format: an XHTML
document with XBRL tags. filings.xbrl.org collects these reports and converts them to
xBRL-JSON, which eurofin downloads (once, then from a local cache).

Reports are immutable once published, so they are cached for good, compressed (a 7 MB report
takes about 0.7 MB). Company searches and each company's list of reports are cached for 12
hours: a report filed in the meantime shows up once that time has passed. If filings.xbrl.org
does not answer, eurofin uses the last answers it saved, whatever their age, and says from which
date; a company it has never looked up gives a `SourceUnavailable` error. Reports are
downloaded up to four at a time (the server is slow per file, typically 20 seconds or more for
one report), and `compare` loads up to four listed groups side by side. Caches written by
eurofin 0.6 (plain JSON) are read as they are and compressed on first use.
Set `EUROFIN_CACHE_DIR` to change where the cache is kept.

## Which facts are used

- Only **consolidated totals**: facts without dimensions (segments, equity components...).
- Only the report's **own fiscal year**: flows covering ~12 months ending on the closing date,
  balances at the closing date. Each year comes from its own report, as originally published
  (later restatements in the next year's comparatives are not applied).
- When a period was filed several times, the most recent filing is used.
- If two consolidated facts disagree, the most precise one is kept and a warning is logged.

## Annual reports only

filings.xbrl.org also holds interim reports (quarterly, half-year) for some companies, such as
Novo Nordisk. A report counts as annual only if it contains consolidated facts for a ~12-month
period ending on its closing date; interim reports are skipped. Once the annual closing date is
known, filings closing more than 10 days away from it are skipped without download.

## Fiscal-year labels

A fiscal year is labelled with the calendar year in which it ends, except years ending in
January or February, labelled with the previous year: 52/53-week years drifting to 1 January
(Ahold Delhaize) and retail years ending on 31 January (Inditex's 2024 year ends in January 2025).
The exact closing date of every value is in `details`.

## Consistency checks

Companies sometimes publish inconsistent data. During validation on about 30 large European
groups, LVMH (2023) and Iberdrola (2024, 2025) tagged the non-controlling interests' share of net
income with the wrong sign. eurofin **never corrects published values**, but checks every
statement and reports problems:

- accounting identities (assets = equity + liabilities, net income = group share + NCI,
  cash-flow subtotals = change in cash...), within the reported rounding; when an error equals
  twice one term, the warning says which sign looks inverted;
- outflows reported as inflows (dividends, capex, lease payments);
- earnings per share against net income (group share) / weighted average shares, when the
  report tags all three: a factor of 2 or more means one of them is mis-scaled (an EPS of 326
  for 3.26 euros, a share count in thousands tagged as units);
- missing fiscal years and mixed currencies.

```python
Company("LVMH").financials().check()
```

The CLI prints these warnings under each statement (`eurofin check lvmh` runs the checks alone),
and the MCP server returns them in `warnings`.

## Coverage

filings.xbrl.org does not cover every country equally: German companies, for example, file with
the national register, which it does not collect, so eurofin finds no data for them.

## Mapping to line items

About 50 line items (`eurofin items`) are mapped to **standard IFRS concepts only**, listed in
`src/eurofin/concepts.py`. When several IFRS concepts have the same meaning (for example
`Revenue` and `RevenueFromContractsWithCustomers`), they are tried in order and the one used
is recorded in `details`.

- Company-specific extension concepts are never mapped; they remain in `Filing.facts()`.
- A concept that is not reported gives `NaN`: nothing is estimated or derived.
- Close but different figures are separate lines. `financial_result` is the net financial
  result a group reports (`FinanceIncomeCost`, positive for a net income); it is never computed
  from `finance_income` and `finance_costs`, which many groups do not report on their own.
  Likewise `interest_expense` (`InterestExpense`) is its own line, never used for
  `finance_costs`, and customers or suppliers alone (`current_trade_receivables`,
  `current_trade_payables`) never stand in for `trade_receivables` or `trade_payables`, which
  include other receivables and payables. `depreciation_amortisation_impairment` (with
  impairment) never stands in for `depreciation_amortisation` (without).
- Net debt is not provided: IFRS has no standard concept for it and each group defines it differently.

## Units and signs

- Values are in full currency units: xBRL-JSON values are already scaled, `decimals` only
  tells how they were rounded (`-6` means to the million).
- The currency is kept with every value (`unit`, `Statement.currencies`).
- In XBRL, expenses and cash outflows are positive numbers. eurofin shows them **negative**,
  like published statements; the raw value and the sign applied are kept in `details`.

## Checks

The test suite runs on trimmed real filings (Vinci, Bouygues, Eiffage) and checks known
values as well as accounting identities: total assets = total equity and liabilities,
equity = group share + non-controlling interests, net income = group share + NCI.
