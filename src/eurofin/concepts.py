"""IFRS concept -> simple name mapping. Single source of truth for every statement line.

Rules (see CLAUDE.md, "Financial data rules"):

* ``concepts`` lists IFRS taxonomy concepts **with the same accounting meaning**, in order of
  preference. The concept actually used is always kept next to the value, so nothing is silent.
* Company-specific extension concepts are never mapped here; they stay available in raw facts.
* ``sign`` converts the XBRL value to the sign shown in published statements. In the IFRS
  taxonomy, expenses and cash outflows are reported as **positive** numbers (debit balance);
  ``sign=-1`` displays them as negative, like the annual report does. Subtotals that can be
  either positive or negative (operating cash flow, profit...) are reported signed: ``sign=1``.
* Net debt is deliberately absent: IFRS has no standard concept for it and each group defines
  it differently.
"""

from __future__ import annotations

import difflib
from dataclasses import dataclass
from typing import Literal

StatementKind = Literal["income", "balance", "cash_flow"]


@dataclass(frozen=True, slots=True)
class LineItem:
    """One line of a normalised statement.

    Attributes:
        name: snake_case name used as the row label (``"revenue"``).
        label: Human-readable English label.
        statement: Which statement the line belongs to.
        concepts: Candidate IFRS concepts with identical meaning, in order of preference.
        instant: ``True`` for balance-sheet (point-in-time) items, ``False`` for flows.
        sign: Multiplier from the XBRL value to the published sign (``1`` or ``-1``).
        per_share: ``True`` for per-share amounts (unit currency/share).
    """

    name: str
    label: str
    statement: StatementKind
    concepts: tuple[str, ...]
    instant: bool
    sign: Literal[1, -1] = 1
    per_share: bool = False


def _i(name: str, label: str, *concepts: str, sign: Literal[1, -1] = 1, per_share: bool = False) -> LineItem:
    return LineItem(name, label, "income", tuple(f"ifrs-full:{c}" for c in concepts), False, sign, per_share)


def _b(name: str, label: str, *concepts: str) -> LineItem:
    return LineItem(name, label, "balance", tuple(f"ifrs-full:{c}" for c in concepts), True)


def _c(name: str, label: str, *concepts: str, sign: Literal[1, -1] = 1) -> LineItem:
    return LineItem(name, label, "cash_flow", tuple(f"ifrs-full:{c}" for c in concepts), False, sign)


LINE_ITEMS: tuple[LineItem, ...] = (
    # --- Income statement -------------------------------------------------------------
    _i("revenue", "Revenue", "Revenue", "RevenueFromContractsWithCustomers"),
    _i("cost_of_sales", "Cost of sales", "CostOfSales", sign=-1),
    _i("gross_profit", "Gross profit", "GrossProfit"),
    _i("employee_expenses", "Employee benefits expense", "EmployeeBenefitsExpense", sign=-1),
    _i(
        "depreciation_amortisation",
        "Depreciation and amortisation",
        "DepreciationAndAmortisationExpense",
        sign=-1,
    ),
    _i("operating_income", "Operating income", "ProfitLossFromOperatingActivities"),
    _i("finance_income", "Finance income", "FinanceIncome"),
    _i("finance_costs", "Finance costs", "FinanceCosts", sign=-1),
    _i(
        "share_of_associates",
        "Share of profit of associates and joint ventures",
        "ShareOfProfitLossOfAssociatesAndJointVenturesAccountedForUsingEquityMethod",
    ),
    _i("profit_before_tax", "Profit before tax", "ProfitLossBeforeTax"),
    _i("income_tax", "Income tax", "IncomeTaxExpenseContinuingOperations", sign=-1),
    _i("net_income", "Net income", "ProfitLoss"),
    _i(
        "net_income_continuing", "Net income from continuing operations", "ProfitLossFromContinuingOperations"
    ),
    _i(
        "net_income_attributable_to_parent",
        "Net income, group share",
        "ProfitLossAttributableToOwnersOfParent",
    ),
    _i(
        "net_income_attributable_to_nci",
        "Net income, non-controlling interests",
        "ProfitLossAttributableToNoncontrollingInterests",
    ),
    _i("eps_basic", "Basic earnings per share", "BasicEarningsLossPerShare", per_share=True),
    _i("eps_diluted", "Diluted earnings per share", "DilutedEarningsLossPerShare", per_share=True),
    # --- Balance sheet ----------------------------------------------------------------
    _b("goodwill", "Goodwill", "Goodwill"),
    _b("intangible_assets", "Intangible assets other than goodwill", "IntangibleAssetsOtherThanGoodwill"),
    _b("property_plant_equipment", "Property, plant and equipment", "PropertyPlantAndEquipment"),
    _b("right_of_use_assets", "Right-of-use assets", "RightofuseAssets"),
    _b("non_current_assets", "Non-current assets", "NoncurrentAssets"),
    _b("inventories", "Inventories", "Inventories"),
    _b("trade_receivables", "Trade and other current receivables", "TradeAndOtherCurrentReceivables"),
    _b("cash_and_equivalents", "Cash and cash equivalents", "CashAndCashEquivalents"),
    _b("current_assets", "Current assets", "CurrentAssets"),
    _b("total_assets", "Total assets", "Assets"),
    _b("equity_attributable_to_parent", "Equity, group share", "EquityAttributableToOwnersOfParent"),
    _b("non_controlling_interests", "Non-controlling interests", "NoncontrollingInterests"),
    _b("total_equity", "Total equity", "Equity"),
    _b(
        "long_term_borrowings",
        "Non-current borrowings",
        "LongtermBorrowings",
        "NoncurrentPortionOfNoncurrentBorrowings",
    ),
    _b("non_current_lease_liabilities", "Non-current lease liabilities", "NoncurrentLeaseLiabilities"),
    _b("non_current_liabilities", "Non-current liabilities", "NoncurrentLiabilities"),
    _b("short_term_borrowings", "Short-term borrowings", "ShorttermBorrowings"),
    _b(
        "current_borrowings",
        "Current borrowings incl. current portion of long-term debt",
        "CurrentBorrowingsAndCurrentPortionOfNoncurrentBorrowings",
    ),
    _b("current_lease_liabilities", "Current lease liabilities", "CurrentLeaseLiabilities"),
    _b("trade_payables", "Trade and other current payables", "TradeAndOtherCurrentPayables"),
    _b("current_liabilities", "Current liabilities", "CurrentLiabilities"),
    _b("total_liabilities", "Total liabilities", "Liabilities"),
    _b("total_equity_and_liabilities", "Total equity and liabilities", "EquityAndLiabilities"),
    # --- Cash flow statement ----------------------------------------------------------
    _c(
        "operating_cash_flow", "Cash flow from operating activities", "CashFlowsFromUsedInOperatingActivities"
    ),
    # Some groups (e.g. Philips, AXA) only report the continuing-operations subtotal: a distinct
    # line, because it excludes discontinued operations.
    _c(
        "operating_cash_flow_continuing",
        "Cash flow from operating activities, continuing operations",
        "CashFlowsFromUsedInOperatingActivitiesContinuingOperations",
    ),
    _c(
        "capex_ppe",
        "Purchase of property, plant and equipment",
        "PurchaseOfPropertyPlantAndEquipment",
        sign=-1,
    ),
    _c(
        "capex_intangibles",
        "Purchase of intangible assets",
        "PurchaseOfIntangibleAssetsClassifiedAsInvestingActivities",
        sign=-1,
    ),
    _c(
        "investing_cash_flow", "Cash flow from investing activities", "CashFlowsFromUsedInInvestingActivities"
    ),
    _c(
        "dividends_paid",
        "Dividends paid",
        "DividendsPaidClassifiedAsFinancingActivities",
        "DividendsPaid",
        sign=-1,
    ),
    _c(
        "lease_payments",
        "Repayment of lease liabilities",
        "PaymentsOfLeaseLiabilitiesClassifiedAsFinancingActivities",
        sign=-1,
    ),
    _c(
        "financing_cash_flow", "Cash flow from financing activities", "CashFlowsFromUsedInFinancingActivities"
    ),
    _c(
        "net_change_in_cash_before_fx",
        "Net change in cash before exchange-rate effects",
        "IncreaseDecreaseInCashAndCashEquivalentsBeforeEffectOfExchangeRateChanges",
    ),
    _c("net_change_in_cash", "Net change in cash", "IncreaseDecreaseInCashAndCashEquivalents"),
)


def items_for(statement: StatementKind) -> tuple[LineItem, ...]:
    """Return the line items of one statement, in display order.

    Example:
        >>> [i.name for i in items_for("income")][:2]
        ['revenue', 'cost_of_sales']
    """
    return tuple(item for item in LINE_ITEMS if item.statement == statement)


def get_item(name: str) -> LineItem:
    """Return a line item by its snake_case name.

    Raises:
        ValueError: Unknown name; the message suggests close names.

    Example:
        >>> get_item("revenue").concepts[0]
        'ifrs-full:Revenue'
        >>> get_item("revenu")
        Traceback (most recent call last):
        ...
        ValueError: Unknown line item 'revenu'. Did you mean: revenue? Run `eurofin items` to list them.
    """
    key = name.strip().lower().replace("-", "_")
    for item in LINE_ITEMS:
        if item.name == key:
            return item
    close = difflib.get_close_matches(key, [i.name for i in LINE_ITEMS], n=3)
    hint = f" Did you mean: {', '.join(close)}?" if close else ""
    raise ValueError(f"Unknown line item {name!r}.{hint} Run `eurofin items` to list them.")
