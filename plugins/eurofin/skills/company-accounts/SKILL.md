---
name: company-accounts
description: Look up and compare the published accounts of European companies (revenue, profit, debt, cash flow, ratios, notes to the accounts) with the eurofin tools. Use when the user asks for financial figures of a European company, listed or not, or wants to compare several.
---

# Accounts of European companies

1. **Find the company.** A listed group works by name, ticker or LEI. For an unlisted company, call
   `find_company`, or use its registry number with the country prefix (`FI:0681365-1`);
   `list_countries` gives the format for each country. If several companies match, ask which one.
2. **Get the figures with the tool made for it.** `get_statement` for a statement,
   `compare_companies` for several companies on one metric, `get_history` for a long period,
   `get_ratios` for margins and returns, `get_report_notes` to explain a figure.
   `list_line_items` gives the exact metric names.
3. **Report them faithfully.**
   - State the currency, the fiscal year and the source report. Fiscal years can end in different
     months, so say so when comparing.
   - Do not add up or rank amounts in different currencies as if they were the same.
   - An empty value means that the company does not report this item. Say so. Never estimate it or
     fill it in from memory.
   - Pass on every warning the tools return: it means that the published accounts do not add up.
   - Say whether the figures are a group's consolidated accounts or those of one company.

If a company is not found, say what is not covered: listed groups from Germany, Ireland and Bulgaria
are missing from the source. Do not replace the missing figures with remembered ones.
