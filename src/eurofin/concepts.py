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
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Literal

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
    # Depreciation and amortisation together with impairment losses (net of reversals), as many
    # groups report them on one line (Heineken, Equinor). A line of its own: never used for
    # depreciation_amortisation, which excludes impairment.
    _i(
        "depreciation_amortisation_impairment",
        "Depreciation, amortisation and impairment",
        "DepreciationAmortisationAndImpairmentLossReversalOfImpairmentLossRecognisedInProfitOrLoss",
        sign=-1,
    ),
    _i("operating_income", "Operating income", "ProfitLossFromOperatingActivities"),
    _i("finance_income", "Finance income", "FinanceIncome"),
    _i("finance_costs", "Finance costs", "FinanceCosts", sign=-1),
    # Interest alone (Ahold, Airbus), a part of finance costs; some groups tag their whole
    # finance costs line with it (Bouygues' "charges financières"). For banks it is the interest
    # paid on deposits and debt. Never mixed with finance_costs.
    _i("interest_expense", "Interest expense", "InterestExpense", sign=-1),
    # The net figure many groups show instead of (or besides) the two lines above: signed,
    # positive for net income (Airbus 2025: 268), negative for a net cost (LVMH 2024: -792).
    # A line of its own, never derived from finance_income and finance_costs. Same name as the
    # national registries' net financial result (France, Norway, Slovakia).
    _i("financial_result", "Financial result (net finance income or cost)", "FinanceIncomeCost"),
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
    # Customers alone, without "other" receivables: a line of its own, as the group reports it.
    _b("current_trade_receivables", "Current trade receivables", "CurrentTradeReceivables"),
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
    # Suppliers alone (IFRS label "Current trade payables"): a line of its own.
    _b("current_trade_payables", "Current trade payables", "TradeAndOtherCurrentPayablesToTradeSuppliers"),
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
    # The IFRS element is "...ClassifiedAsInvestingActivities"; there is no plain
    # "PurchaseOfPropertyPlantAndEquipment". The element that also includes intangibles and
    # investment property (Michelin) is a different, wider line and is not mapped.
    _c(
        "capex_ppe",
        "Purchase of property, plant and equipment",
        "PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities",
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


# ---------------------------------------------------------------------------------------------
# French statutory accounts (INPI "bilans saisis", French GAAP / plan comptable général).
#
# Amounts are read from the cerfa tax-return lines keyed in by INPI. Line codes and columns come
# from INPI's technical documentation (v5, June 2025, section E). Only the current-year column
# of each filing is used, as for ESEF reports. Items that have an IFRS twin with the same
# meaning reuse its name; French-only subtotals get their own names.
# ---------------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class CerfaLine:
    """One amount of a cerfa form as keyed in by INPI.

    Attributes:
        page: INPI page number (e.g. 1 = assets, 3 = income statement for complete accounts).
        code: Cerfa line code (e.g. ``"FJ"``: net revenue of complete accounts).
        column: ``"m1"`` to ``"m4"``; the current-year column for that page and layout.
        factor: ``1`` to add the line, ``-1`` to subtract it (e.g. exceptional charges).
    """

    page: int
    code: str
    column: str
    factor: Literal[1, -1] = 1

    @property
    def ref(self) -> str:
        """Provenance label kept in ``details["concept"]``, e.g. ``"cerfa:FJ"``."""
        return f"cerfa:{self.code}"


def cerfa_formula(lines: Sequence[CerfaLine], *, prefix: str = "cerfa:") -> str:
    """Readable formula of a sum of cerfa lines.

    Example:
        >>> cerfa_formula([CerfaLine(2, "290", "m1"), CerfaLine(2, "300", "m1", -1)])
        'cerfa:290-cerfa:300'
        >>> cerfa_formula([CerfaLine(3, "FY", "m3"), CerfaLine(3, "FZ", "m3")], prefix="")
        'FY+FZ'
    """
    text = ""
    for i, line in enumerate(lines):
        op = "-" if line.factor < 0 else ("+" if i else "")
        text += f"{op}{prefix}{line.code}"
    return text


@dataclass(frozen=True, slots=True)
class FrenchLineItem:
    """A normalised line read from French statutory accounts.

    Attributes:
        name: snake_case row label (``"revenue"``).
        label: Human-readable English label.
        statement: Which statement the line belongs to.
        instant: ``True`` for balance-sheet items.
        layouts: Cerfa lines per accounts type (``"C"`` complete, ``"S"`` simplified, ``"K"``
            consolidated). The value
            is the sum of the lines filled in (a blank box is nil); ``NaN`` if none is.
        sign: Multiplier to the published sign: expenses are keyed in positive and shown negative.
    """

    name: str
    label: str
    statement: StatementKind
    instant: bool
    layouts: dict[str, tuple[CerfaLine, ...]]
    sign: Literal[1, -1] = 1


def _fi(
    name: str,
    label: str,
    c: list[tuple[Any, ...]],
    s: list[tuple[Any, ...]],
    sign: Literal[1, -1] = 1,
) -> FrenchLineItem:
    return FrenchLineItem(name, label, "income", False, _layouts(c, s), sign)


def _fb(
    name: str, label: str, c: list[tuple[int, str, str]], s: list[tuple[int, str, str]]
) -> FrenchLineItem:
    return FrenchLineItem(name, label, "balance", True, _layouts(c, s))


def _layouts(
    c: list[tuple[int, str, str]], s: list[tuple[int, str, str]]
) -> dict[str, tuple[CerfaLine, ...]]:
    layouts = {"C": tuple(CerfaLine(*x) for x in c), "S": tuple(CerfaLine(*x) for x in s)}
    return {k: v for k, v in layouts.items() if v}


# Complete accounts (cerfa 2050-2053): page 1 assets (m3 = net N), page 2 liabilities (m1 = N),
# page 3 income statement (m3 = total N), page 4 income statement continued (m1 = N).
# Simplified accounts (cerfa 2033): page 1 balance sheet (m3 = net N for assets and N for
# liabilities), page 2 income statement (m1 = N).
FR_LINE_ITEMS: tuple[FrenchLineItem, ...] = (
    # Income statement
    # Simplified accounts: 209, 215 and 217 are the "of which export" boxes, already included
    # in 210, 214 and 218, so they are not added.
    _fi(
        "revenue",
        "Revenue (chiffre d'affaires net)",
        [(3, "FJ", "m3")],
        [(2, "210", "m1"), (2, "214", "m1"), (2, "218", "m1")],
    ),
    _fi("operating_revenue", "Total operating revenue", [(3, "FR", "m3")], [(2, "232", "m1")]),
    _fi(
        "employee_expenses",
        "Wages and social charges",
        [(3, "FY", "m3"), (3, "FZ", "m3")],
        [(2, "250", "m1"), (2, "252", "m1")],
        sign=-1,
    ),
    _fi(
        "operating_income",
        "Operating income (résultat d'exploitation)",
        [(3, "GG", "m3")],
        [(2, "270", "m1")],
    ),
    _fi("finance_income", "Financial income", [(3, "GP", "m3")], [(2, "280", "m1")]),
    _fi("finance_costs", "Financial expenses", [(3, "GU", "m3")], [(2, "294", "m1")], sign=-1),
    _fi("financial_result", "Financial result (résultat financier)", [(3, "GV", "m3")], []),
    _fi(
        "exceptional_result",
        "Exceptional result (résultat exceptionnel)",
        [(4, "HI", "m1")],
        [(2, "290", "m1"), (2, "300", "m1", -1)],  # no subtotal on simplified forms
    ),
    _fi("employee_profit_sharing", "Employee profit-sharing", [(4, "HJ", "m1")], [], sign=-1),
    _fi("income_tax", "Income tax", [(4, "HK", "m1")], [(2, "306", "m1")], sign=-1),
    _fi("net_income", "Net income (bénéfice ou perte)", [(4, "HN", "m1")], [(2, "310", "m1")]),
    # Balance sheet
    _fb("non_current_assets", "Fixed assets, net (actif immobilisé)", [(1, "BJ", "m3")], [(1, "044", "m3")]),
    _fb("current_assets", "Current assets incl. prepaid expenses", [(1, "CJ", "m3")], [(1, "096", "m3")]),
    _fb("cash", "Cash at bank and in hand (disponibilités)", [(1, "CF", "m3")], [(1, "084", "m3")]),
    _fb("total_assets", "Total assets", [(1, "CO", "m3")], [(1, "110", "m3")]),
    _fb("share_capital", "Share capital", [(2, "DA", "m1")], [(1, "120", "m3")]),
    _fb("total_equity", "Equity (capitaux propres)", [(2, "DL", "m1")], [(1, "142", "m3")]),
    _fb("provisions", "Provisions for risks and charges", [(2, "DR", "m1")], [(1, "154", "m3")]),
    _fb("total_debts", "Total debts (dettes)", [(2, "EC", "m1")], [(1, "176", "m3")]),
    _fb(
        "total_equity_and_liabilities", "Total equity and liabilities", [(2, "EE", "m1")], [(1, "180", "m3")]
    ),
)


def _fk(
    name: str, label: str, statement: StatementKind, *lines: tuple[Any, ...], sign: Literal[1, -1] = 1
) -> FrenchLineItem:
    return FrenchLineItem(
        name, label, statement, statement == "balance", {"K": tuple(CerfaLine(*x) for x in lines)}, sign
    )


# Consolidated accounts (INPI type "K"), keyed in on the consolidated form described in INPI's
# API documentation ("Postes associés aux comptes consolidés", v4, May 2024): page 1 assets
# (m3 = net N), page 2 equity and liabilities (m1 = N), page 3 income statement (m3 = total N),
# page 4 income statement continued (m1 = N). Item names follow the IFRS items so that groups
# compare with listed ones. Left out on purpose, after comparing 19 listed groups' INPI figures
# with their ESEF reports: income tax (HK), keyed in with either sign (expense positive for about
# a third of the accounts, negative for the others); and equity (DL), the group share on the form
# but the total equity, minorities included, in about half of the accounts, with nothing to tell
# which (e.g. Vinci: total in 2024, group share in 2025).
FR_CONSOLIDATED_ITEMS: tuple[FrenchLineItem, ...] = (
    _fk("revenue", "Revenue (chiffre d'affaires net)", "income", (3, "FJ", "m3")),
    _fk("operating_revenue", "Total operating revenue", "income", (3, "FR", "m3")),
    _fk("operating_income", "Operating income (résultat d'exploitation)", "income", (3, "GG", "m3")),
    _fk("finance_income", "Financial income", "income", (3, "GP", "m3")),
    _fk("finance_costs", "Financial expenses", "income", (3, "GU", "m3"), sign=-1),
    _fk("financial_result", "Financial result (résultat financier)", "income", (3, "GV", "m3")),
    _fk("exceptional_result", "Exceptional result (résultat exceptionnel)", "income", (4, "HI", "m1")),
    _fk(
        "net_income",
        "Consolidated net income (résultat net de l'ensemble consolidé)",
        "income",
        (4, "R6", "m1"),
    ),
    _fk("net_income_attributable_to_parent", "Net income, group share", "income", (4, "R8", "m1")),
    _fk("net_income_attributable_to_nci", "Net income, minority interests", "income", (4, "R7", "m1")),
    # A1 "écarts d'acquisition" and A2 "survaleurs - goodwill" are two names for one line:
    # groups fill in one or the other (never both in the 187 accounts checked).
    _fk("goodwill", "Goodwill (écarts d'acquisition)", "balance", (1, "A1", "m3"), (1, "A2", "m3")),
    _fk("non_current_assets", "Fixed assets, net (actif immobilisé)", "balance", (1, "BJ", "m3")),
    _fk("current_assets", "Current assets incl. prepaid expenses", "balance", (1, "CJ", "m3")),
    _fk("cash", "Cash at bank and in hand (disponibilités)", "balance", (1, "CF", "m3")),
    _fk("total_assets", "Total assets", "balance", (1, "CO", "m3")),
    _fk("share_capital", "Share capital", "balance", (2, "DA", "m1")),
    _fk(
        "non_controlling_interests", "Minority interests (intérêts minoritaires)", "balance", (2, "P7", "m1")
    ),
    _fk("provisions", "Provisions for risks and charges", "balance", (2, "DR", "m1")),
    _fk("total_debts", "Total debts (dettes)", "balance", (2, "EC", "m1")),
    _fk("total_equity_and_liabilities", "Total equity and liabilities", "balance", (2, "EE", "m1")),
)


def _sk(
    name: str,
    label: str,
    statement: StatementKind,
    pod: list[tuple[int, int]],
    muj: list[tuple[int, int]],
    sign: Literal[1, -1] = 1,
) -> FrenchLineItem:
    """A Slovak line: ``(table, row)`` cells of template 699 (Úč POD) and 687 (Úč MUJ), summed."""
    layouts = {
        "699": tuple(CerfaLine(t, str(r), "N") for t, r in pod),
        "687": tuple(CerfaLine(t, str(r), "N") for t, r in muj),
    }
    return FrenchLineItem(name, label, statement, statement == "balance", layouts, sign)


# Slovak statutory accounts (Slovak GAAP), from the forms filed with the Register of Financial
# Statements: template 699 "Úč POD" (standard) and 687 "Úč MUJ" (micro entities). Tables: 1
# assets (net amounts), 2 equity and liabilities, 3 income statement. Expenses are reported as
# positive costs on the forms, hence ``sign=-1``. Row numbers are those printed on the forms.
SK_LINE_ITEMS: tuple[FrenchLineItem, ...] = (
    # Micro entities have no net turnover line: their revenue is the sales of goods (02) and of
    # own products and services (03).
    _sk("revenue", "Net turnover (čistý obrat)", "income", [(3, 1)], [(3, 2), (3, 3)]),
    _sk(
        "operating_revenue",
        "Total operating income (výnosy z hospodárskej činnosti)",
        "income",
        [(3, 2)],
        [(3, 1)],
    ),
    _sk("employee_expenses", "Personnel expenses (osobné náklady)", "income", [(3, 15)], [(3, 12)], sign=-1),
    _sk(
        "depreciation_amortisation",
        "Depreciation, amortisation and impairment of fixed assets",
        "income",
        [(3, 21)],
        [(3, 14)],
        sign=-1,
    ),
    _sk(
        "operating_income",
        "Operating result (výsledok z hospodárskej činnosti)",
        "income",
        [(3, 27)],
        [(3, 18)],
    ),
    _sk("finance_income", "Income from financial activities", "income", [(3, 29)], [(3, 20)]),
    _sk("finance_costs", "Expenses of financial activities", "income", [(3, 45)], [(3, 27)], sign=-1),
    _sk(
        "financial_result", "Financial result (výsledok z finančnej činnosti)", "income", [(3, 55)], [(3, 34)]
    ),
    _sk("profit_before_tax", "Profit before tax", "income", [(3, 56)], [(3, 35)]),
    _sk("income_tax", "Income tax", "income", [(3, 57)], [(3, 36)], sign=-1),
    _sk("net_income", "Net profit or loss after tax", "income", [(3, 61)], [(3, 38)]),
    _sk("intangible_assets", "Intangible fixed assets", "balance", [(1, 3)], [(1, 3)]),
    _sk("property_plant_equipment", "Tangible fixed assets", "balance", [(1, 11)], [(1, 4)]),
    _sk("non_current_assets", "Non-current assets (neobežný majetok)", "balance", [(1, 2)], [(1, 2)]),
    _sk("inventories", "Inventories", "balance", [(1, 34)], [(1, 15)]),
    _sk("trade_receivables", "Current trade receivables", "balance", [(1, 54)], [(1, 18)]),
    _sk("current_assets", "Current assets (obežný majetok)", "balance", [(1, 33)], [(1, 14)]),
    _sk("cash", "Cash and bank accounts", "balance", [(1, 71)], [(1, 22)]),
    _sk("total_assets", "Total assets", "balance", [(1, 1)], [(1, 1)]),
    _sk("share_capital", "Share capital", "balance", [(2, 81)], [(2, 26)]),
    _sk("total_equity", "Equity (vlastné imanie)", "balance", [(2, 80)], [(2, 25)]),
    _sk("provisions", "Provisions, long and short term", "balance", [(2, 118), (2, 136)], [(2, 36), (2, 43)]),
    _sk("bank_loans", "Bank loans, long and short term", "balance", [(2, 121), (2, 139)], [(2, 37), (2, 44)]),
    _sk("trade_payables", "Current trade payables", "balance", [(2, 123)], [(2, 39)]),
    # Accruals and deferred income (C.) are outside liabilities (B.) on Slovak forms.
    _sk(
        "total_liabilities",
        "Liabilities incl. provisions and bank loans (záväzky)",
        "balance",
        [(2, 101)],
        [(2, 34)],
    ),
    _sk("total_equity_and_liabilities", "Total equity and liabilities", "balance", [(2, 79)], [(2, 24)]),
)


def _lv(
    name: str, label: str, statement: StatementKind, *fields: str, sign: Literal[1, -1] = 1
) -> FrenchLineItem:
    """A Latvian line: columns of the annual report figures datasets, summed."""
    table = {"balance": 1, "income": 2, "cash_flow": 3}[statement]
    lines = tuple(CerfaLine(table, f, "N") for f in fields)
    return FrenchLineItem(name, label, statement, statement == "balance", {"lv": lines}, sign)


# Latvian annual reports, from the figures the Register of Enterprises publishes as open data
# (one column per line, the same for every company, statutory and consolidated reports alike).
# The income statement gives expenses as positive costs, hence ``sign=-1``; it has no operating
# profit line, so ``operating_income`` is missing rather than computed. The register lists
# provisions apart from liabilities. Cash flow lines other than the totals are left out: their
# sign differs from one report to the next (about a quarter of reports give capital expenditure
# as a negative amount), and a sign is never guessed.
LV_LINE_ITEMS: tuple[FrenchLineItem, ...] = (
    _lv("revenue", "Net turnover (neto apgrozījums)", "income", "net_turnover"),
    _lv(
        "cost_of_sales",
        "Cost of sales (function of expense format)",
        "income",
        "by_function_cost_of_goods_sold",
        sign=-1,
    ),
    _lv("gross_profit", "Gross profit (function of expense format)", "income", "by_function_gross_profit"),
    _lv(
        "employee_expenses",
        "Staff costs (nature of expense format)",
        "income",
        "by_nature_labour_expenses",
        sign=-1,
    ),
    _lv(
        "depreciation_amortisation",
        "Depreciation, amortisation and write-downs (nature of expense format)",
        "income",
        "by_nature_depreciation_expenses",
        sign=-1,
    ),
    _lv("finance_income", "Other interest and similar income", "income", "other_interest_revenues"),
    _lv("finance_costs", "Interest and similar expenses", "income", "interest_expenses", sign=-1),
    _lv("profit_before_tax", "Profit before corporate income tax", "income", "income_before_income_taxes"),
    _lv("income_tax", "Corporate income tax for the year", "income", "provision_for_income_taxes", sign=-1),
    _lv("net_income", "Profit or loss for the year", "income", "net_income"),
    _lv("intangible_assets", "Intangible assets", "balance", "intangible_assets"),
    _lv("property_plant_equipment", "Fixed assets (pamatlīdzekļi)", "balance", "fixed_assets"),
    _lv("non_current_assets", "Total non-current assets", "balance", "total_non_current_assets"),
    _lv("inventories", "Inventories", "balance", "inventories"),
    _lv("trade_receivables", "Receivables (debitori)", "balance", "accounts_receivable"),
    _lv("current_assets", "Total current assets", "balance", "total_current_assets"),
    _lv("cash", "Cash", "balance", "cash"),
    _lv("total_assets", "Total assets", "balance", "total_assets"),
    _lv("total_equity", "Equity (non-controlling interests included in group reports)", "balance", "equity"),
    _lv("provisions", "Provisions", "balance", "provisions"),
    _lv(
        "non_current_liabilities",
        "Non-current liabilities (provisions excluded)",
        "balance",
        "non_current_liabilities",
    ),
    _lv("current_liabilities", "Current liabilities", "balance", "current_liabilities"),
    _lv(
        "total_liabilities",
        "Liabilities and provisions",
        "balance",
        "non_current_liabilities",
        "current_liabilities",
        "provisions",
    ),
    _lv("total_equity_and_liabilities", "Total equity and liabilities", "balance", "total_equities"),
    _lv(
        "operating_cash_flow",
        "Net cash flow from operating activities",
        "cash_flow",
        "cfo_im_net_operating_cash_flow",
        "cfo_dm_net_operating_cash_flow",
    ),
    _lv(
        "investing_cash_flow",
        "Net cash flow from investing activities",
        "cash_flow",
        "cfi_net_investing_cash_flow",
    ),
    _lv(
        "financing_cash_flow",
        "Net cash flow from financing activities",
        "cash_flow",
        "cff_net_financing_cash_flow",
    ),
    _lv("net_change_in_cash", "Net change in cash", "cash_flow", "net_increase"),
)


def latvian_items_for(statement: StatementKind) -> tuple[FrenchLineItem, ...]:
    """Latvian line items of one statement, in display order.

    Example:
        >>> [i.name for i in latvian_items_for("cash_flow")][:2]
        ['operating_cash_flow', 'investing_cash_flow']
    """
    return tuple(item for item in LV_LINE_ITEMS if item.statement == statement)


def _ee(
    name: str, label: str, statement: StatementKind, *elements: str, pdf: str | None = None
) -> FrenchLineItem:
    """An Estonian line: report elements, summed; ``pdf`` is the label of a PDF filer's figure."""
    layouts = {"ee": tuple(CerfaLine(0, e, "N") for e in elements)}
    if pdf is not None:
        layouts["ee-pdf"] = (CerfaLine(0, f"pdf:{pdf}", "N"),)
    return FrenchLineItem(name, label, statement, statement == "balance", layouts, 1)


# Estonian annual reports, from the key elements the e-Business Register publishes as open data
# for every report filed since 2019 (Estonian GAAP taxonomy). Expenses are already negative there
# (staff costs, depreciation), so no sign is flipped. Group reports give each element again with
# the suffix "Consolidated". Companies reporting under IFRS file a PDF: the register then gives
# only their revenue, total assets and headcount (``ee-pdf``). Equity plus current and non-current
# liabilities equals total assets: provisions are within liabilities.
EE_LINE_ITEMS: tuple[FrenchLineItem, ...] = (
    _ee("revenue", "Revenue (müügitulu)", "income", "Revenue", pdf="Müügitulu"),
    _ee("employee_expenses", "Staff costs (tööjõukulud)", "income", "EmployeeExpense"),
    _ee(
        "depreciation_amortisation",
        "Depreciation and impairment of fixed assets",
        "income",
        "DepreciationAndImpairmentLossReversal",
    ),
    _ee("operating_income", "Operating profit (ärikasum)", "income", "TotalProfitLoss"),
    _ee("profit_before_tax", "Profit before income tax", "income", "TotalProfitLossBeforeTax"),
    _ee(
        "net_income",
        "Profit or loss for the year (aruandeaasta kasum)",
        "income",
        "TotalAnnualPeriodProfitLoss",
    ),
    _ee("non_current_assets", "Non-current assets (põhivarad)", "balance", "NonCurrentAssets"),
    _ee("current_assets", "Current assets (käibevarad)", "balance", "CurrentAssets"),
    _ee("cash", "Cash and cash equivalents", "balance", "CashAndCashEquivalents"),
    _ee("total_assets", "Total assets", "balance", "Assets", pdf="Varad"),
    _ee("share_capital", "Share capital at nominal value", "balance", "IssuedCapital"),
    _ee("total_equity", "Equity (omakapital)", "balance", "Equity"),
    _ee("non_current_liabilities", "Non-current liabilities", "balance", "NonCurrentLiabilities"),
    _ee("current_liabilities", "Current liabilities", "balance", "CurrentLiabilities"),
    _ee(
        "total_liabilities",
        "Liabilities (current and non-current)",
        "balance",
        "NonCurrentLiabilities",
        "CurrentLiabilities",
    ),
)


def _uk(
    name: str, label: str, statement: StatementKind, *concepts: str, instant: bool, sign: Literal[1, -1] = 1
) -> LineItem:
    return LineItem(name, label, statement, tuple(f"uk:{c}" for c in concepts), instant, sign)


# UK accounts filed with Companies House (FRS 102 / FRS 105, "core" taxonomy of the Financial
# Reporting Council). Expenses and the tax charge are tagged positive (checked on every filing
# of a daily bulk file with an income statement: gross profit = turnover - cost of sales and
# profit = profit before tax - tax in all of them), hence ``sign=-1``. The UK balance sheet
# format gives no total assets: it runs from fixed and current assets through creditors due
# within one year to net assets, and that is what is shown; total assets is never computed.
# Creditors are one concept split by a maturity dimension: ``uk:Creditors[WithinOneYear]`` and
# ``uk:Creditors[AfterOneYear]`` name the dimensional facts read for current and non-current
# liabilities. Small companies may file without an income statement ("filleted" accounts).
UK_LINE_ITEMS: tuple[LineItem, ...] = (
    _uk("revenue", "Turnover", "income", "TurnoverRevenue", instant=False),
    _uk("cost_of_sales", "Cost of sales", "income", "CostSales", instant=False, sign=-1),
    _uk("gross_profit", "Gross profit", "income", "GrossProfitLoss", instant=False),
    _uk("distribution_costs", "Distribution costs", "income", "DistributionCosts", instant=False, sign=-1),
    _uk(
        "administrative_expenses",
        "Administrative expenses",
        "income",
        "AdministrativeExpenses",
        instant=False,
        sign=-1,
    ),
    _uk("operating_income", "Operating profit", "income", "OperatingProfitLoss", instant=False),
    _uk(
        "profit_before_tax",
        "Profit before tax",
        "income",
        "ProfitLossOnOrdinaryActivitiesBeforeTax",
        instant=False,
    ),
    _uk(
        "income_tax",
        "Tax on profit",
        "income",
        "TaxTaxCreditOnProfitOrLossOnOrdinaryActivities",
        instant=False,
        sign=-1,
    ),
    _uk("net_income", "Profit for the year", "income", "ProfitLoss", instant=False),
    _uk(
        "employee_expenses",
        "Staff costs",
        "income",
        "StaffCostsEmployeeBenefitsExpense",
        instant=False,
        sign=-1,
    ),
    _uk("intangible_assets", "Intangible assets", "balance", "IntangibleAssets", instant=True),
    _uk(
        "property_plant_equipment", "Tangible fixed assets", "balance", "PropertyPlantEquipment", instant=True
    ),
    _uk("non_current_assets", "Fixed assets", "balance", "FixedAssets", instant=True),
    _uk("inventories", "Stocks", "balance", "TotalInventories", instant=True),
    _uk("trade_receivables", "Debtors", "balance", "Debtors", instant=True),
    _uk("cash", "Cash at bank and in hand", "balance", "CashBankOnHand", instant=True),
    _uk("current_assets", "Current assets", "balance", "CurrentAssets", instant=True),
    _uk(
        "current_liabilities",
        "Creditors: amounts falling due within one year",
        "balance",
        "Creditors[WithinOneYear]",
        instant=True,
    ),
    _uk(
        "net_current_assets",
        "Net current assets (liabilities)",
        "balance",
        "NetCurrentAssetsLiabilities",
        instant=True,
    ),
    _uk(
        "total_assets_less_current_liabilities",
        "Total assets less current liabilities",
        "balance",
        "TotalAssetsLessCurrentLiabilities",
        instant=True,
    ),
    _uk(
        "non_current_liabilities",
        "Creditors: amounts falling due after more than one year",
        "balance",
        "Creditors[AfterOneYear]",
        instant=True,
    ),
    _uk(
        "provisions",
        "Provisions for liabilities",
        "balance",
        "ProvisionsForLiabilitiesBalanceSheetSubtotal",
        instant=True,
    ),
    _uk("net_assets", "Net assets (liabilities)", "balance", "NetAssetsLiabilities", instant=True),
    _uk("total_equity", "Capital and reserves", "balance", "Equity", instant=True),
)


def uk_items_for(statement: StatementKind) -> tuple[LineItem, ...]:
    """UK line items of one statement.

    Example:
        >>> [i.name for i in uk_items_for("income")][:3]
        ['revenue', 'cost_of_sales', 'gross_profit']
    """
    return tuple(item for item in UK_LINE_ITEMS if item.statement == statement)


def _ro(
    name: str, label: str, statement: StatementKind, *codes: str, sign: Literal[1, -1] = 1
) -> FrenchLineItem:
    """A Romanian line: ANAF indicators added up, ``-I17`` subtracts one (a loss)."""
    lines = tuple(CerfaLine(0, c.lstrip("-"), "N", -1 if c.startswith("-") else 1) for c in codes)
    return FrenchLineItem(name, label, statement, statement == "balance", {"ro": lines}, sign)


# Romanian annual accounts, from the indicators ANAF publishes for every company (forms filed with
# the tax administration, fiscal years from 2019 through the web service). Profit and loss are two
# indicators each (one of them is nil): profit minus loss. Total expenses are published positive
# and shown negative. Total assets are the form's "total activ": fixed assets + current assets +
# prepaid expenses, which equals debts + deferred income + provisions + equity in every filing of
# fiscal 2024 (968,704 companies checked).
RO_LINE_ITEMS: tuple[FrenchLineItem, ...] = (
    _ro("revenue", "Net turnover (cifra de afaceri netă)", "income", "I13"),
    _ro("total_income", "Total income (venituri totale)", "income", "I14"),
    _ro("total_expenses", "Total expenses (cheltuieli totale)", "income", "I15", sign=-1),
    _ro("profit_before_tax", "Gross profit or loss (profit brut - pierdere brută)", "income", "I16", "-I17"),
    _ro("net_income", "Net profit or loss (profit net - pierdere netă)", "income", "I18", "-I19"),
    _ro("non_current_assets", "Fixed assets (active imobilizate)", "balance", "I1"),
    _ro("current_assets", "Current assets (active circulante)", "balance", "I2"),
    _ro("inventories", "Stocks (stocuri)", "balance", "I3"),
    _ro("receivables", "Receivables (creanțe)", "balance", "I4"),
    _ro("cash", "Cash and bank accounts (casa și conturi la bănci)", "balance", "I5"),
    _ro("prepaid_expenses", "Prepaid expenses (cheltuieli în avans)", "balance", "I6"),
    _ro(
        "total_assets",
        "Total assets (fixed + current assets + prepaid expenses)",
        "balance",
        "I1",
        "I2",
        "I6",
    ),
    _ro("total_liabilities", "Debts (datorii)", "balance", "I7"),
    _ro("deferred_income", "Deferred income (venituri în avans)", "balance", "I8"),
    _ro("provisions", "Provisions (provizioane)", "balance", "I9"),
    _ro("share_capital", "Subscribed paid-up capital (capital subscris vărsat)", "balance", "I11"),
    _ro("total_equity", "Equity (capitaluri proprii)", "balance", "I10"),
)


def _no(
    name: str, label: str, statement: StatementKind, path: str, *, sign: Literal[1, -1] = 1
) -> FrenchLineItem:
    """A Norwegian line: one figure of the published accounts, by its path in the document."""
    return FrenchLineItem(
        name, label, statement, statement == "balance", {"no": (CerfaLine(0, path, "N"),)}, sign
    )


_NO_PL = "resultatregnskapResultat."
_NO_OP = _NO_PL + "driftsresultat."
_NO_FIN = _NO_PL + "finansresultat."
_NO_EQ = "egenkapitalGjeld."

# Norwegian annual accounts, from the key figures the Register of Company Accounts publishes for
# the last three years filed (Accounting Act or IFRS). Expenses and the tax charge are published
# positive (operating income = operating revenue - operating expenses, profit = profit before tax
# - tax in every one of 600 accounts checked) and shown negative; a negative tax charge is a tax
# income. A few companies file their financial or operating expenses negative: the identity then
# shows it and the value is left empty (see ``NorwegianCompany``). Total assets equal equity plus
# debt (provisions are within debt).
NO_LINE_ITEMS: tuple[FrenchLineItem, ...] = (
    _no("revenue", "Sales revenue (salgsinntekter)", "income", _NO_OP + "driftsinntekter.salgsinntekter"),
    _no(
        "operating_revenue",
        "Total operating revenue (sum driftsinntekter)",
        "income",
        _NO_OP + "driftsinntekter.sumDriftsinntekter",
    ),
    _no(
        "employee_expenses",
        "Payroll expenses (lønnskostnad)",
        "income",
        _NO_OP + "driftskostnad.loennskostnad",
        sign=-1,
    ),
    _no(
        "operating_expenses",
        "Total operating expenses (sum driftskostnader)",
        "income",
        _NO_OP + "driftskostnad.sumDriftskostnad",
        sign=-1,
    ),
    _no("operating_income", "Operating profit (driftsresultat)", "income", _NO_OP + "driftsresultat"),
    _no(
        "finance_income",
        "Financial income (sum finansinntekter)",
        "income",
        _NO_FIN + "finansinntekt.sumFinansinntekter",
    ),
    _no(
        "finance_costs",
        "Financial expenses (sum finanskostnader)",
        "income",
        _NO_FIN + "finanskostnad.sumFinanskostnad",
        sign=-1,
    ),
    _no("financial_result", "Net financial items (netto finans)", "income", _NO_FIN + "nettoFinans"),
    _no(
        "profit_before_tax",
        "Profit before tax (ordinært resultat før skattekostnad)",
        "income",
        _NO_PL + "ordinaertResultatFoerSkattekostnad",
    ),
    _no(
        "income_tax",
        "Tax on ordinary profit (skattekostnad)",
        "income",
        _NO_PL + "ordinaertResultatSkattekostnad",
        sign=-1,
    ),
    _no("net_income", "Profit for the year (årsresultat)", "income", _NO_PL + "aarsresultat"),
    _no("goodwill", "Goodwill", "balance", "eiendeler.goodwill"),
    _no(
        "non_current_assets",
        "Fixed assets (sum anleggsmidler)",
        "balance",
        "eiendeler.anleggsmidler.sumAnleggsmidler",
    ),
    _no("inventories", "Inventories (sum varer)", "balance", "eiendeler.sumVarer"),
    _no("receivables", "Receivables (sum fordringer)", "balance", "eiendeler.sumFordringer"),
    _no(
        "current_investments",
        "Current investments (sum investeringer)",
        "balance",
        "eiendeler.sumInvesteringer",
    ),
    _no(
        "cash",
        "Bank deposits and cash (bankinnskudd og kontanter)",
        "balance",
        "eiendeler.sumBankinnskuddOgKontanter",
    ),
    _no(
        "current_assets",
        "Current assets (sum omløpsmidler)",
        "balance",
        "eiendeler.omloepsmidler.sumOmloepsmidler",
    ),
    _no("total_assets", "Total assets (sum eiendeler)", "balance", "eiendeler.sumEiendeler"),
    _no(
        "paid_in_equity",
        "Paid-in equity (innskutt egenkapital)",
        "balance",
        _NO_EQ + "egenkapital.innskuttEgenkapital.sumInnskuttEgenkaptial",
    ),
    _no(
        "retained_earnings",
        "Retained earnings (opptjent egenkapital)",
        "balance",
        _NO_EQ + "egenkapital.opptjentEgenkapital.sumOpptjentEgenkapital",
    ),
    _no("total_equity", "Equity (sum egenkapital)", "balance", _NO_EQ + "egenkapital.sumEgenkapital"),
    _no(
        "non_current_liabilities",
        "Long-term liabilities (sum langsiktig gjeld)",
        "balance",
        _NO_EQ + "gjeldOversikt.langsiktigGjeld.sumLangsiktigGjeld",
    ),
    _no(
        "current_liabilities",
        "Short-term liabilities (sum kortsiktig gjeld)",
        "balance",
        _NO_EQ + "gjeldOversikt.kortsiktigGjeld.sumKortsiktigGjeld",
    ),
    _no("total_liabilities", "Total debt (sum gjeld)", "balance", _NO_EQ + "gjeldOversikt.sumGjeld"),
    _no(
        "total_equity_and_liabilities",
        "Total equity and debt (sum egenkapital og gjeld)",
        "balance",
        _NO_EQ + "sumEgenkapitalGjeld",
    ),
)


def _be(
    name: str, label: str, statement: StatementKind, code: str, *, sign: Literal[1, -1] = 1
) -> FrenchLineItem:
    """A Belgian line: one heading of the standard format, by its official code."""
    return FrenchLineItem(
        name, label, statement, statement == "balance", {"be": (CerfaLine(0, code, "N"),)}, sign
    )


# Belgian annual accounts filed with the National Bank of Belgium's Central Balance Sheet Office,
# by heading code of the standard format (full, abbreviated and micro models share the codes; a
# heading a model has not, or a company left empty, is missing). Charges are filed positive:
# operating profit (9901) + financial income (75/76B) - financial charges (65/66B) = profit before
# tax (9903), and 9903 - taxes (67/77) = profit for the year (9904), checked by hand on full,
# abbreviated and micro filings. Small companies may file the gross operating margin (9900)
# instead of their turnover (70).
BE_LINE_ITEMS: tuple[FrenchLineItem, ...] = (
    _be("revenue", "Turnover (70)", "income", "70"),
    _be("operating_revenue", "Operating income (70/76A)", "income", "70/76A"),
    _be("gross_margin", "Gross operating margin (9900, abbreviated and micro models)", "income", "9900"),
    _be(
        "raw_materials_and_goods",
        "Raw materials, consumables and goods for resale (60)",
        "income",
        "60",
        sign=-1,
    ),
    _be("services_and_other_goods", "Services and other goods (61)", "income", "61", sign=-1),
    _be(
        "employee_expenses", "Remuneration, social security costs and pensions (62)", "income", "62", sign=-1
    ),
    _be(
        "depreciation_amortisation",
        "Depreciation and amounts written off fixed assets (630)",
        "income",
        "630",
        sign=-1,
    ),
    _be("operating_expenses", "Operating charges (60/66A)", "income", "60/66A", sign=-1),
    _be("operating_income", "Operating profit or loss (9901)", "income", "9901"),
    _be("finance_income", "Financial income (75/76B)", "income", "75/76B"),
    _be("finance_costs", "Financial charges (65/66B)", "income", "65/66B", sign=-1),
    _be("profit_before_tax", "Profit or loss for the period before taxes (9903)", "income", "9903"),
    _be("income_tax", "Income taxes (67/77)", "income", "67/77", sign=-1),
    _be("net_income", "Profit or loss for the period (9904)", "income", "9904"),
    _be("intangible_assets", "Intangible fixed assets (21)", "balance", "21"),
    _be("property_plant_equipment", "Tangible fixed assets (22/27)", "balance", "22/27"),
    _be("financial_fixed_assets", "Financial fixed assets (28)", "balance", "28"),
    _be("non_current_assets", "Fixed assets (21/28)", "balance", "21/28"),
    _be("inventories", "Stocks and contracts in progress (3)", "balance", "3"),
    _be("receivables", "Amounts receivable within one year (40/41)", "balance", "40/41"),
    _be("current_investments", "Current investments (50/53)", "balance", "50/53"),
    _be("cash", "Cash at bank and in hand (54/58)", "balance", "54/58"),
    _be("current_assets", "Current assets (29/58)", "balance", "29/58"),
    _be("total_assets", "Total assets (20/58)", "balance", "20/58"),
    _be("share_capital", "Contribution / capital (10/11)", "balance", "10/11"),
    _be("total_equity", "Equity (10/15)", "balance", "10/15"),
    _be("provisions", "Provisions and deferred taxes (16)", "balance", "16"),
    _be("non_current_liabilities", "Amounts payable after more than one year (17)", "balance", "17"),
    _be("current_liabilities", "Amounts payable within one year (42/48)", "balance", "42/48"),
    _be("total_liabilities", "Amounts payable (17/49)", "balance", "17/49"),
    _be("total_equity_and_liabilities", "Total liabilities (10/49)", "balance", "10/49"),
)


def belgian_items_for(statement: StatementKind) -> tuple[FrenchLineItem, ...]:
    """Belgian line items of one statement, in display order.

    Example:
        >>> [i.name for i in belgian_items_for("income")][:2]
        ['revenue', 'operating_revenue']
    """
    return tuple(item for item in BE_LINE_ITEMS if item.statement == statement)


def _lu(name: str, label: str, statement: StatementKind, line: str) -> FrenchLineItem:
    """A Luxembourg line: one line of the eCDF forms, by STATEC's identifier."""
    return FrenchLineItem(
        name, label, statement, statement == "balance", {"lu": (CerfaLine(0, line, "N"),)}, 1
    )


# Luxembourg annual accounts filed through eCDF, from STATEC's open data, by STATEC's line
# identifier. The profit and loss account is filed as a signed sum: charges are negative and the
# lines add up to the result (checked on every one of 29,000 accounts of fiscal 2024), so values
# are kept as filed (a positive charge, such as a tax refund, is a genuine reversal). There is no
# operating profit or profit before tax line. Abbreviated accounts give the gross result
# (turnover + other operating income - raw materials and external charges) instead of turnover,
# and their creditors split by maturity; full accounts split them by kind.
LU_LINE_ITEMS: tuple[FrenchLineItem, ...] = (
    _lu("revenue", "Net turnover (chiffre d'affaires net)", "income", "7_Chida_2010"),
    _lu("gross_margin", "Gross result (résultat brut, abbreviated accounts)", "income", "8_ResultBrut_2016"),
    _lu("other_operating_income", "Other operating income", "income", "7_AutExpl_2020"),
    _lu(
        "raw_materials_and_external_charges",
        "Raw materials and consumables and other external charges",
        "income",
        "6_MatPremAutExt_2016",
    ),
    _lu("employee_expenses", "Staff costs (frais de personnel)", "income", "6_Perso_2010"),
    _lu(
        "depreciation_amortisation",
        "Value adjustments on formation expenses, tangible and intangible fixed assets",
        "income",
        "8_CorrValFraisEtabIICII_2016",
    ),
    _lu("other_operating_expenses", "Other operating charges", "income", "6_AutExpl_2020"),
    _lu("income_from_participations", "Income from participating interests", "income", "7_ProdPart_2016"),
    _lu("interest_income", "Other interest receivable and similar income", "income", "7_AutIntProdFin_2016"),
    _lu(
        "financial_value_adjustments",
        "Value adjustments on financial assets and current investments",
        "income",
        "8_CorrValIFValMobAC_2016",
    ),
    _lu("finance_costs", "Interest payable and similar charges", "income", "6_IntCharFin_2016"),
    _lu("income_tax", "Tax on profit or loss", "income", "6_ImpResult_2010"),
    _lu("profit_after_tax", "Profit or loss after taxation", "income", "8_ResultAprImp_2016"),
    _lu("other_taxes", "Other taxes not shown above", "income", "6_AutImp_2010"),
    _lu("net_income", "Profit or loss for the financial year", "income", "8_ResultEx_2020"),
    _lu("formation_expenses", "Formation expenses", "balance", "2_FraisEtab_2010"),
    _lu("intangible_assets", "Intangible assets", "balance", "2_ImmoIncorp_2010"),
    _lu("property_plant_equipment", "Tangible assets", "balance", "2_ImmoCorp_2010"),
    _lu("financial_fixed_assets", "Financial assets", "balance", "2_ImmoFin_2020"),
    _lu("non_current_assets", "Fixed assets (actif immobilisé)", "balance", "2_AI_2010"),
    _lu("inventories", "Stocks", "balance", "3_Stocks_2010"),
    _lu("receivables", "Debtors (créances)", "balance", "4_Crea_2010"),
    _lu("current_investments", "Investments (valeurs mobilières)", "balance", "5_FinValMob_2020"),
    _lu("cash", "Cash at bank and in hand", "balance", "5_FinAvoir_2010"),
    _lu("current_assets", "Current assets (actif circulant)", "balance", "2_AC_2010"),
    _lu("total_assets", "Total assets", "balance", "0_Actif_2010"),
    _lu("share_capital", "Subscribed capital", "balance", "1_CapSous_2010"),
    _lu("share_premium", "Share premium account", "balance", "1_Primes_2010"),
    _lu("reserves", "Reserves", "balance", "1_Res_2016"),
    _lu("retained_earnings", "Profit or loss brought forward", "balance", "1_ResultRep_2010"),
    _lu("total_equity", "Capital and reserves (capitaux propres)", "balance", "1_CapProp_2010"),
    _lu("provisions", "Provisions", "balance", "1_Provis_2010"),
    _lu("total_liabilities", "Creditors (dettes)", "balance", "1_Dett_2016"),
    _lu(
        "current_liabilities",
        "Creditors due within one year (abbreviated accounts)",
        "balance",
        "1_DettMoins_2016",
    ),
    _lu(
        "non_current_liabilities",
        "Creditors due after more than one year (abbreviated accounts)",
        "balance",
        "1_DettPlus_2016",
    ),
    _lu(
        "total_equity_and_liabilities", "Total capital, reserves and liabilities", "balance", "0_Passif_2010"
    ),
)


def luxembourg_items_for(statement: StatementKind) -> tuple[FrenchLineItem, ...]:
    """Luxembourg line items of one statement, in display order.

    Example:
        >>> [i.name for i in luxembourg_items_for("income")][:2]
        ['revenue', 'gross_margin']
    """
    return tuple(item for item in LU_LINE_ITEMS if item.statement == statement)


def norwegian_items_for(statement: StatementKind) -> tuple[FrenchLineItem, ...]:
    """Norwegian line items of one statement, in display order.

    Example:
        >>> [i.name for i in norwegian_items_for("income")][:2]
        ['revenue', 'operating_revenue']
    """
    return tuple(item for item in NO_LINE_ITEMS if item.statement == statement)


def romanian_items_for(statement: StatementKind) -> tuple[FrenchLineItem, ...]:
    """Romanian line items of one statement, in display order.

    Example:
        >>> [i.name for i in romanian_items_for("income")][:2]
        ['revenue', 'total_income']
    """
    return tuple(item for item in RO_LINE_ITEMS if item.statement == statement)


def estonian_items_for(statement: StatementKind) -> tuple[FrenchLineItem, ...]:
    """Estonian line items of one statement, in display order.

    Example:
        >>> [i.name for i in estonian_items_for("income")][:2]
        ['revenue', 'employee_expenses']
    """
    return tuple(item for item in EE_LINE_ITEMS if item.statement == statement)


def slovak_items_for(statement: StatementKind) -> tuple[FrenchLineItem, ...]:
    """Slovak line items of one statement, in display order.

    Example:
        >>> [i.name for i in slovak_items_for("income")][:2]
        ['revenue', 'operating_revenue']
    """
    return tuple(item for item in SK_LINE_ITEMS if item.statement == statement)


def french_items_for(statement: StatementKind, *, consolidated: bool = False) -> tuple[FrenchLineItem, ...]:
    """Return the French line items of one statement, in display order.

    Statutory accounts by default; ``consolidated=True`` gives the consolidated accounts' items.

    Example:
        >>> [i.name for i in french_items_for("income")][:2]
        ['revenue', 'operating_revenue']
    """
    items = FR_CONSOLIDATED_ITEMS if consolidated else FR_LINE_ITEMS
    return tuple(item for item in items if item.statement == statement)


def french_items_all() -> list[FrenchLineItem]:
    """Every French line item, statutory and consolidated, with all its layouts merged.

    Example:
        >>> sorted(next(i for i in french_items_all() if i.name == "revenue").layouts)
        ['C', 'K', 'S']
    """
    merged: dict[str, FrenchLineItem] = {}
    for item in (*FR_LINE_ITEMS, *FR_CONSOLIDATED_ITEMS):
        known = merged.get(item.name)
        if known is None:
            merged[item.name] = item
        else:
            merged[item.name] = FrenchLineItem(
                known.name,
                known.label,
                known.statement,
                known.instant,
                {**known.layouts, **item.layouts},
                known.sign,
            )
    return list(merged.values())


def _dk(
    name: str,
    label: str,
    statement: StatementKind,
    *concepts: str,
    instant: bool,
    sign: Literal[1, -1] = 1,
) -> LineItem:
    return LineItem(name, label, statement, tuple(f"fsa:{c}" for c in concepts), instant, sign)


# Danish statutory accounts (Danish Financial Statements Act, "fsa" taxonomy of the Danish
# Business Authority). Expenses are reported positive there, hence ``sign=-1``. Signs and
# values checked by hand against Konica Minolta Business Solutions Denmark's 2022/23 report.
DK_LINE_ITEMS: tuple[LineItem, ...] = (
    _dk("revenue", "Revenue (nettoomsætning)", "income", "Revenue", instant=False),
    # Not IFRS gross profit: Danish "bruttofortjeneste" is revenue minus cost of sales AND
    # other external expenses, plus other operating income. Small companies may start here.
    _dk("gross_result", "Gross result (bruttofortjeneste)", "income", "GrossProfitLoss", instant=False),
    _dk("employee_expenses", "Staff costs", "income", "EmployeeBenefitsExpense", instant=False, sign=-1),
    _dk(
        "depreciation_amortisation",
        "Depreciation, amortisation and impairment",
        "income",
        "DepreciationAmortisationExpenseAndImpairmentLossesOfPropertyPlantAndEquipmentAndIntangibleAssets"
        "RecognisedInProfitOrLoss",
        instant=False,
        sign=-1,
    ),
    _dk(
        "operating_income",
        "Operating income (resultat før finansielle poster)",
        "income",
        "ProfitLossFromOrdinaryOperatingActivities",
        instant=False,
    ),
    _dk("finance_income", "Other financial income", "income", "OtherFinanceIncome", instant=False),
    _dk(
        "finance_costs", "Other financial expenses", "income", "OtherFinanceExpenses", instant=False, sign=-1
    ),
    _dk(
        "profit_before_tax",
        "Profit before tax",
        "income",
        "ProfitLossFromOrdinaryActivitiesBeforeTax",
        instant=False,
    ),
    _dk("income_tax", "Tax on profit for the year", "income", "TaxExpense", instant=False, sign=-1),
    _dk("net_income", "Net income (årets resultat)", "income", "ProfitLoss", instant=False),
    _dk("intangible_assets", "Intangible assets", "balance", "IntangibleAssets", instant=True),
    _dk(
        "property_plant_equipment",
        "Property, plant and equipment",
        "balance",
        "PropertyPlantAndEquipment",
        instant=True,
    ),
    _dk("non_current_assets", "Fixed assets (anlægsaktiver)", "balance", "NoncurrentAssets", instant=True),
    _dk("inventories", "Inventories", "balance", "Inventories", instant=True),
    _dk("trade_receivables", "Trade receivables", "balance", "ShorttermTradeReceivables", instant=True),
    _dk("cash_and_equivalents", "Cash", "balance", "CashAndCashEquivalents", instant=True),
    _dk("current_assets", "Current assets", "balance", "CurrentAssets", instant=True),
    _dk("total_assets", "Total assets", "balance", "Assets", instant=True),
    _dk("share_capital", "Share capital (selskabskapital)", "balance", "ContributedCapital", instant=True),
    _dk("total_equity", "Equity", "balance", "Equity", instant=True),
    _dk("provisions", "Provisions", "balance", "Provisions", instant=True),
    _dk(
        "non_current_liabilities",
        "Long-term liabilities (langfristede gældsforpligtelser, excl. provisions)",
        "balance",
        "LongtermLiabilitiesOtherThanProvisions",
        instant=True,
    ),
    _dk(
        "current_liabilities",
        "Short-term liabilities (kortfristede gældsforpligtelser, excl. provisions)",
        "balance",
        "ShorttermLiabilitiesOtherThanProvisions",
        instant=True,
    ),
    _dk("trade_payables", "Trade payables", "balance", "ShorttermTradePayables", instant=True),
    _dk(
        "total_equity_and_liabilities",
        "Total equity and liabilities",
        "balance",
        "LiabilitiesAndEquity",
        instant=True,
    ),
    # Cash flow statement (class C and D reports). Totals are signed; payments are reported
    # positive (checked against the totals of several reports), hence ``sign=-1``.
    _dk(
        "operating_cash_flow",
        "Cash flow from operating activities",
        "cash_flow",
        "CashFlowsFromUsedInOperatingActivities",
        instant=False,
    ),
    _dk(
        "capex_ppe",
        "Purchase of property, plant and equipment",
        "cash_flow",
        "PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities",
        instant=False,
        sign=-1,
    ),
    _dk(
        "capex_intangibles",
        "Purchase of intangible assets",
        "cash_flow",
        "PurchaseOfIntangibleAssetsClassifiedAsInvestingActivities",
        instant=False,
        sign=-1,
    ),
    _dk(
        "investing_cash_flow",
        "Cash flow from investing activities",
        "cash_flow",
        "CashFlowsFromUsedInInvestingActivities",
        instant=False,
    ),
    _dk(
        "dividends_paid",
        "Dividends paid",
        "cash_flow",
        "DividendPaidCashFlow",
        "DividendsPaidClassifiedAsFinancingActivities",
        instant=False,
        sign=-1,
    ),
    _dk(
        "financing_cash_flow",
        "Cash flow from financing activities",
        "cash_flow",
        "CashFlowsFromUsedInFinancingActivities",
        instant=False,
    ),
    # Operating + investing + financing: exchange-rate adjustments of cash are a separate line.
    _dk(
        "net_change_in_cash_before_fx",
        "Net change in cash before exchange-rate effects",
        "cash_flow",
        "NetIncreaseDecreaseInCashAndCashEquivalents",
        instant=False,
    ),
)


def _fin(name: str, label: str, statement: StatementKind, code: str, *, instant: bool) -> LineItem:
    return LineItem(name, label, statement, (f"fi_MC:{code}",), instant)


# Finnish statutory accounts (Accounting Act, SBR taxonomy of the Finnish Trade Register).
# Each line is an accounting code of the "fi_MC" code list; the codes and their English and
# Finnish labels come from the official SBR-DPM database (avoindata.suomi.fi). Signs below are
# for statements that report expenses negative (their effect on profit); statements that
# report them as positive costs get the lines of FI_COST_CODES flipped (sign=-1), statement by
# statement: see eurofin.sources.prh.cost_convention. Checked on Suomen ympäristöopisto SYKLI
# Oy (0681365-1, both conventions) against independently published figures, and against the
# subtotals of 297 statements for 2024 and 117 for 2025.
FI_LINE_ITEMS: tuple[LineItem, ...] = (
    _fin("revenue", "Revenue (liikevaihto)", "income", "x673", instant=False),
    _fin("other_operating_income", "Other operating income", "income", "x49", instant=False),
    _fin("materials_and_services", "Materials and services", "income", "x758", instant=False),
    _fin("employee_expenses", "Personnel expenses", "income", "x5", instant=False),
    _fin(
        "depreciation_amortisation",
        "Depreciation, amortisation and impairment",
        "income",
        "x448",
        instant=False,
    ),
    _fin("other_operating_expenses", "Other operating expenses", "income", "x1869", instant=False),
    _fin("operating_income", "Operating profit (liikevoitto)", "income", "x689", instant=False),
    _fin("net_finance_items", "Financial income and expenses", "income", "x12", instant=False),
    # Not IFRS profit before tax: Finnish appropriations (change in depreciation difference,
    # group contributions) come after this line.
    _fin(
        "profit_before_appropriations_and_tax",
        "Profit before appropriations and taxes",
        "income",
        "x738",
        instant=False,
    ),
    _fin("income_tax", "Income taxes", "income", "x541", instant=False),
    _fin("net_income", "Profit for the financial year (tilikauden voitto)", "income", "x740", instant=False),
    _fin("intangible_assets", "Intangible assets", "balance", "x551", instant=True),
    _fin("property_plant_equipment", "Tangible assets", "balance", "x816", instant=True),
    _fin("financial_investments", "Investments (non-current)", "balance", "x583", instant=True),
    _fin("non_current_assets", "Non-current assets (pysyvät vastaavat)", "balance", "x513", instant=True),
    _fin("inventories", "Inventories (vaihto-omaisuus)", "balance", "x807", instant=True),
    _fin("trade_receivables", "Trade receivables (short-term)", "balance", "x1769", instant=True),
    _fin("cash_and_equivalents", "Cash in hand and at banks", "balance", "x399", instant=True),
    _fin("current_assets", "Current assets (vaihtuvat vastaavat)", "balance", "x435", instant=True),
    _fin("total_assets", "Total assets (vastaavaa)", "balance", "x360", instant=True),
    _fin("share_capital", "Share capital", "balance", "x4116", instant=True),
    _fin("total_equity", "Equity (oma pääoma)", "balance", "x376", instant=True),
    _fin("accumulated_appropriations", "Accumulated appropriations", "balance", "x432", instant=True),
    _fin("provisions", "Provisions (pakolliset varaukset)", "balance", "x746", instant=True),
    _fin("non_current_liabilities", "Non-current liabilities", "balance", "x1830", instant=True),
    _fin("current_liabilities", "Current liabilities", "balance", "x1811", instant=True),
    _fin("trade_payables", "Trade payables (short-term)", "balance", "x1819", instant=True),
    _fin(
        "total_liabilities",
        "Liabilities (vieras pääoma, without provisions)",
        "balance",
        "x424",
        instant=True,
    ),
    _fin(
        "total_equity_and_liabilities",
        "Total equity and liabilities (vastattavaa)",
        "balance",
        "x481",
        instant=True,
    ),
)


# Lines whose sign depends on the statement's convention: operating expenses, net financial
# items (reported as a net cost under the "positive" convention) and income taxes.
FI_COST_CODES = frozenset(f"fi_MC:{c}" for c in ("x758", "x5", "x448", "x1869", "x12", "x541"))


def finnish_items_for(statement: StatementKind) -> tuple[LineItem, ...]:
    """Return the Finnish statutory-accounts line items of one statement, in display order.

    Example:
        >>> [i.name for i in finnish_items_for("income")][:2]
        ['revenue', 'other_operating_income']
    """
    return tuple(item for item in FI_LINE_ITEMS if item.statement == statement)


def danish_items_for(statement: StatementKind) -> tuple[LineItem, ...]:
    """Return the Danish statutory-accounts line items of one statement, in display order.

    Example:
        >>> [i.name for i in danish_items_for("income")][:2]
        ['revenue', 'gross_result']
    """
    return tuple(item for item in DK_LINE_ITEMS if item.statement == statement)


def metric_info(name: str) -> tuple[str, str, StatementKind, bool]:
    """Return ``(name, label, statement, per_share)`` of a metric, IFRS or French GAAP.

    Raises:
        ValueError: Unknown metric, with close names suggested.

    Example:
        >>> metric_info("cash")
        ('cash', 'Cash at bank and in hand (disponibilités)', 'balance', False)
    """
    for item in LINE_ITEMS:
        if item.name == name:
            return item.name, item.label, item.statement, item.per_share
    for fr in FR_LINE_ITEMS:
        if fr.name == name:
            return fr.name, fr.label, fr.statement, False
    for dk in DK_LINE_ITEMS:
        if dk.name == name:
            return dk.name, dk.label, dk.statement, False
    for fi in FI_LINE_ITEMS:
        if fi.name == name:
            return fi.name, fi.label, fi.statement, False
    for sk in SK_LINE_ITEMS:
        if sk.name == name:
            return sk.name, sk.label, sk.statement, False
    for uk in UK_LINE_ITEMS:
        if uk.name == name:
            return uk.name, uk.label, uk.statement, False
    for lv in LV_LINE_ITEMS:
        if lv.name == name:
            return lv.name, lv.label, lv.statement, False
    for ee in EE_LINE_ITEMS:
        if ee.name == name:
            return ee.name, ee.label, ee.statement, False
    for ro in RO_LINE_ITEMS:
        if ro.name == name:
            return ro.name, ro.label, ro.statement, False
    for no in NO_LINE_ITEMS:
        if no.name == name:
            return no.name, no.label, no.statement, False
    for be in BE_LINE_ITEMS:
        if be.name == name:
            return be.name, be.label, be.statement, False
    for lu in LU_LINE_ITEMS:
        if lu.name == name:
            return lu.name, lu.label, lu.statement, False
    get_item(name)  # raises with suggestions
    raise AssertionError("unreachable")  # pragma: no cover
