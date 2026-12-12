# How numbers are produced

Wrong numbers would make eurofin useless, so the rules are strict and explicit.

## Source

EU-listed companies publish their annual financial report in the ESEF format: an XHTML
document with XBRL tags. filings.xbrl.org collects these reports and converts them to
xBRL-JSON, which eurofin downloads (once, then from a local cache).

## Which facts are used

- Only **consolidated totals**: facts without dimensions (segments, equity components...).
- Only the report's **own fiscal year**: flows covering ~12 months ending on the closing date,
  balances at the closing date. Each year comes from its own report, as originally published
  (later restatements in the next year's comparatives are not applied).
- When a period was filed several times, the most recent filing is used.
- If two consolidated facts disagree, the most precise one is kept and a warning is logged.

## Mapping to line items

About 50 line items (`eurofin items`) are mapped to **standard IFRS concepts only**, listed in
`src/eurofin/concepts.py`. When several IFRS concepts have the same meaning (for example
`Revenue` and `RevenueFromContractsWithCustomers`), they are tried in order and the one used
is recorded in `details`.

- Company-specific extension concepts are never mapped; they remain in `Filing.facts()`.
- A concept that is not reported gives `NaN`: nothing is estimated or derived.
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
