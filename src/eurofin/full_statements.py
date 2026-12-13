"""Full statements: every line as the company presents it, not only the normalised items.

The layout (lines, order, depth, totals, signs) comes from the presentation linkbase of the
most recent filing; each year's values come from that year's own filing, as reported.
"""

from __future__ import annotations

import logging
import re
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

import pandas as pd

from eurofin.concepts import LINE_ITEMS, StatementKind
from eurofin.exceptions import EurofinError
from eurofin.filing import _ANNUAL_DAYS, Fact, Filing
from eurofin.statements import _DETAIL_COLUMNS, Statement
from eurofin.taxonomy import (
    Node,
    Role,
    ifrs_labels,
    label_for,
    parse_labels,
    parse_presentation,
    read_package_files,
)

logger = logging.getLogger(__name__)

# Standard IFRS role codes: 2xxxxx balance sheet, 3xxxxx income statement, 4xxxxx other
# comprehensive income, 5xxxxx cash flow, 6xxxxx changes in equity.
_ROLE_CODE = re.compile(r"role-([2-6])\d{5}\b")
_CODE_KIND: dict[str, StatementKind] = {"2": "balance", "3": "income", "5": "cash_flow"}
_BALANCE_ANCHORS = {"ifrs-full:Assets", "ifrs-full:EquityAndLiabilities", "ifrs-full:Liabilities"}
_STATEMENT_OF = {concept: item.statement for item in LINE_ITEMS for concept in item.concepts}


@dataclass(frozen=True)
class Layout:
    """How a filing presents its statements."""

    roles: list[Role]
    labels: list[dict[str, dict[str, str]]]  # company labels first, then IFRS labels

    def label(self, node: Node) -> str:
        return label_for(node.concept, node.label_role, *self.labels)


def load_layout(filing: Filing) -> Layout:
    """Presentation trees and labels of a filing (two small downloads, then cached).

    Raises:
        EurofinError: The filing has no package, or its presentation cannot be read.
    """
    cache = filing.client.cache
    key = f"{filing.id}-layout-v1"
    cached = cache.get(key)
    if cached is None:
        if not filing.package_url:
            raise EurofinError(
                f"Filing {filing.id} has no taxonomy package: full statements are unavailable."
            )
        files = read_package_files(filing.client, filing.package_url)
        known = {f.concept.rpartition(":")[2]: f.concept for f in filing.facts()}
        roles = [
            r
            for name, data in files.items()
            if name.lower().endswith("pre.xml")
            for r in parse_presentation(data, known)
        ]
        by_lang = {
            name.lower().rpartition("lab-")[2][:2]: parse_labels(data, known)
            for name, data in files.items()
            if "lab" in name.lower().rpartition("/")[2]
        }
        company = by_lang.get("en") or next(iter(by_lang.values()), {})
        cached = {
            "roles": [
                {"uri": r.uri, "nodes": [[n.concept, n.depth, n.label_role] for n in r.nodes]} for r in roles
            ],
            "labels": company,
        }
        cache.set(key, cached)
    roles = [Role(r["uri"], tuple(Node(c, d, lr) for c, d, lr in r["nodes"])) for r in cached["roles"]]
    if not roles:
        raise EurofinError(
            f"Filing {filing.id} has no readable presentation: full statements are unavailable."
        )
    version = _ifrs_version(filing.report())
    standard = ifrs_labels(version, cache=cache) if version else {}
    return Layout(roles, [cached["labels"], standard])


def _ifrs_version(report: dict[str, Any]) -> str | None:
    namespace = report.get("documentInfo", {}).get("namespaces", {}).get("ifrs-full", "")
    match = re.search(r"/(\d{4}-\d{2}-\d{2})/", namespace)
    return match.group(1) if match else None


def statement_roles(roles: Sequence[Role], kind: StatementKind) -> list[Role]:
    """The presentation trees of one statement (the balance sheet may span two: assets, liabilities).

    Standard IFRS role codes are used when the company kept them; otherwise each tree is
    classified by the statement its known concepts belong to.

    Example:
        >>> [r.uri for r in statement_roles(layout.roles, "balance")]  # doctest: +SKIP
        ['https://www.vinci.com/role/BilanActif', 'https://www.vinci.com/role/BilanPassif']
    """
    coded = [r for r in roles if (m := _ROLE_CODE.search(r.uri)) and _CODE_KIND.get(m.group(1)) == kind]
    if coded:
        return coded if kind == "balance" else coded[:1]
    scored = []
    for role in roles:
        counts = Counter(_STATEMENT_OF[c] for c in role.concepts() if c in _STATEMENT_OF)
        if counts and counts.most_common(1)[0][0] == kind and counts[kind] >= 2:
            scored.append((counts[kind], -len(role.nodes), role))
    if kind == "balance":
        return [r for _, _, r in scored if r.concepts() & _BALANCE_ANCHORS]
    return [max(scored, key=lambda x: x[:2])[2]] if scored else []


def _annual_start(filing: Filing) -> date | None:
    """First day of the filing's fiscal year, from its consolidated annual durations."""
    starts = Counter(
        f.period_start
        for f in filing.facts()
        if not f.dimensions
        and f.period_start is not None
        and f.period_end == filing.period_end
        and (f.period_end - f.period_start).days + 1 in _ANNUAL_DAYS
    )
    return starts.most_common(1)[0][0] if starts else None


def _value(filing: Filing, node: Node, kind: StatementKind, start: date | None) -> Fact | None:
    if "periodStart" in node.label_role:  # opening balance, e.g. cash at the beginning of the year
        if start is None:
            return None
        opening = start - timedelta(days=1)
        matches = [
            f
            for f in filing.facts()
            if f.concept == node.concept
            and not f.dimensions
            and f.is_instant
            and f.period_end == opening
            and f.value is not None
        ]
        return max(matches, key=lambda f: f.decimals if f.decimals is not None else -99) if matches else None
    first = kind == "balance"
    return filing.fact(node.concept, instant=first) or filing.fact(node.concept, instant=not first)


def build_full_statement(
    kind: StatementKind, company: str, filings: Sequence[Any], *, include_empty: bool = False
) -> Statement:
    """Every line of a statement as presented in the most recent filing, one column per year.

    Values keep the company's presentation signs (a "negated" line shows ``-value``); the raw
    XBRL value and the sign applied are in ``details``. ``outline`` gives each line's depth and
    whether it is a heading.

    Example:
        >>> fin = Company("Vinci").financials(years=2)  # doctest: +SKIP
        >>> fin.income_statement(full=True).to_df()  # doctest: +SKIP
    """
    ordered: list[Filing] = sorted({f.fiscal_year: f for f in filings}.values(), key=lambda f: f.fiscal_year)
    if not ordered:
        return Statement(kind, company, pd.DataFrame(), pd.DataFrame(columns=_DETAIL_COLUMNS))
    layout = load_layout(ordered[-1])
    nodes = [n for role in statement_roles(layout.roles, kind) for n in role.nodes]
    if not nodes:
        raise EurofinError(
            f"Could not find the {kind.replace('_', ' ')} among the presentations of {company}'s report."
        )

    starts = {f.fiscal_year: _annual_start(f) for f in ordered}
    rows: list[tuple[str, Node]] = []
    used: Counter[str] = Counter()
    records: list[dict[str, Any]] = []
    for node in nodes:
        label = layout.label(node)
        if node.abstract:  # a heading: "Assets:"; the same heading nested again adds nothing
            label = label.rstrip(":") + ":"
            if used[label]:
                continue
        used[label] += 1
        if used[label] > 1:
            label = f"{label} ({used[label]})"
        rows.append((label, node))
        if node.abstract:
            continue
        sign = -1 if "negated" in node.label_role else 1
        for filing in ordered:
            fact = _value(filing, node, kind, starts[filing.fiscal_year])
            if fact is None or not isinstance(fact.value, float):  # text facts have no place here
                continue
            records.append(
                {
                    "item": label,
                    "fiscal_year": filing.fiscal_year,
                    "value": fact.value * sign + 0.0,
                    "concept": node.concept,
                    "xbrl_value": fact.value,
                    "sign": sign,
                    "unit": fact.unit,
                    "decimals": fact.decimals,
                    "period_start": fact.period_start,
                    "period_end": fact.period_end,
                    "filing_id": filing.id,
                }
            )

    years = [f.fiscal_year for f in ordered]
    table = pd.DataFrame(index=[label for label, _ in rows], columns=years, dtype=float)
    for rec in records:
        table.loc[rec["item"], rec["fiscal_year"]] = rec["value"]
    keep = _rows_to_keep(rows, table, include_empty)
    shown = [(label, n) for label, n in rows if label in keep]
    outline = pd.DataFrame(
        [
            {"item": label, "concept": n.concept, "depth": depth, "abstract": n.abstract}
            for (label, n), depth in zip(shown, _display_depths([n for _, n in shown]), strict=True)
        ],
        columns=["item", "concept", "depth", "abstract"],
    )
    table = table.loc[[label for label, _ in rows if label in keep]]
    table.index.name = "item"
    table.columns.name = "fiscal_year"
    return Statement(kind, company, table, pd.DataFrame(records, columns=_DETAIL_COLUMNS), outline=outline)


def _display_depths(nodes: list[Node]) -> list[int]:
    """Indentation of the lines shown: one step per heading actually shown above a line."""
    open_headings: list[int] = []  # presentation depths of the headings above the current line
    depths = []
    for node in nodes:
        while open_headings and open_headings[-1] >= node.depth:
            open_headings.pop()
        depths.append(len(open_headings))
        if node.abstract:
            open_headings.append(node.depth)
    return depths


def _rows_to_keep(rows: list[tuple[str, Node]], table: pd.DataFrame, include_empty: bool) -> set[str]:
    """Lines with a value, and the headings above them; empty lines only if asked."""
    keep: set[str] = set()
    pending: list[tuple[int, str]] = []  # headings waiting for a line with a value below them
    for label, node in rows:
        while pending and pending[-1][0] >= node.depth:
            pending.pop()
        if node.abstract:
            pending.append((node.depth, label))
            continue
        if include_empty or table.loc[label].notna().any():
            keep.add(label)
            keep.update(heading for _, heading in pending)
            pending.clear()
    return keep
