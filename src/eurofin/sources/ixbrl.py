"""Inline XBRL (iXBRL) reader: the numbers tagged in an HTML annual report, as facts.

UK companies file their accounts with Companies House as iXBRL: an HTML document whose figures
carry XBRL tags (``<ix:nonFraction name="core:Equity" contextRef="c1" unitRef="GBP"
decimals="0" scale="3" sign="-">1,234</ix:nonFraction>``). This module reads them with the
standard library's tolerant HTML parser (filed documents are not always well-formed XML).

A tagged figure becomes a :class:`~eurofin.filing.Fact` with its value in full units: the
displayed number is read with the document's format (``1,234.5`` or ``1.234,5``; a dash is
zero), multiplied by ``10**scale``, and negated when ``sign="-"``. Concepts are named by
taxonomy family rather than by the document's own prefixes, which vary from one software to the
next: every FRS 102 core concept is ``uk:<Name>`` (``uk:Equity``), whatever its prefix (``core``,
``ns5``, ``uk-core``...) and taxonomy year.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from datetime import date
from html.parser import HTMLParser

from eurofin.filing import Fact

logger = logging.getLogger(__name__)

# Namespace URI patterns -> stable prefixes (any taxonomy year).
_FAMILIES = (
    (re.compile(r"^https?://xbrl\.frc\.org\.uk/fr/[\d-]+/core$"), "uk"),
    (re.compile(r"^https?://xbrl\.frc\.org\.uk/cd/[\d-]+/business$"), "uk-bus"),
    (re.compile(r"^https?://xbrl\.frc\.org\.uk/reports/[\d-]+/direp$"), "uk-direp"),
    (re.compile(r"^https?://xbrl\.frc\.org\.uk/char/[\d-]+/char$"), "uk-char"),
    (re.compile(r"^https?://xbrl\.ifrs\.org/taxonomy/[\d-]+/ifrs-full$"), "ifrs-full"),
    (re.compile(r"^http://www\.xbrl\.org/\d{4}/iso4217$"), "iso4217"),
    (re.compile(r"^http://www\.xbrl\.org/\d{4}/instance$"), "xbrli"),
)
_DASHES = {"-", "–", "—", "nil", ""}


def _family(uri: str, prefix: str) -> str:
    for pattern, name in _FAMILIES:
        if pattern.match(uri):
            return name
    return prefix


@dataclass
class _Context:
    start: date | None = None
    end: date | None = None
    instant: date | None = None
    dimensions: dict[str, str] = field(default_factory=dict)


@dataclass
class _Pending:
    """An open ``ix:nonFraction`` whose displayed text is being collected."""

    attrs: dict[str, str]
    text: list[str] = field(default_factory=list)
    depth: int = 0


class _Reader(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.namespaces: dict[str, str] = {}
        self.contexts: dict[str, _Context] = {}
        self.units: dict[str, list[str]] = {}
        self.raw_facts: list[tuple[dict[str, str], str]] = []
        self._context: tuple[str, _Context] | None = None
        self._unit: str | None = None
        self._member: str | None = None  # dimension of an explicit member being read
        self._capture: str | None = None  # element whose text is being read
        self._buffer: list[str] = []
        self._numbers: list[_Pending] = []

    # -- elements ------------------------------------------------------------------------------

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = {k: v or "" for k, v in attrs}
        for key, uri in values.items():
            if key.startswith("xmlns:"):
                self.namespaces.setdefault(key[6:], uri)
        local = tag.rsplit(":", 1)[-1]
        if self._numbers:
            if local == "nonfraction":
                self._numbers[-1].depth += 1  # a nested figure: its text belongs to the outer one too
            return
        if local == "context" and ":" in tag:
            self._context = (values.get("id", ""), _Context())
        elif local == "unit" and ":" in tag:
            self._unit = values.get("id", "")
            self.units[self._unit] = []
        elif local in ("explicitmember", "typedmember") and self._context is not None:
            self._member = values.get("dimension", "")
            self._start_capture(local)
        elif local in ("startdate", "enddate", "instant", "measure") and ":" in tag:
            self._start_capture(local)
        elif local == "nonfraction" and ":" in tag:
            self._numbers.append(_Pending(values))

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        local = tag.rsplit(":", 1)[-1]
        if local == "nonfraction" and not self._numbers:  # <ix:nonFraction xsi:nil="true"/>
            self.raw_facts.append(({k: v or "" for k, v in attrs}, ""))
        else:
            self.handle_starttag(tag, attrs)
            if local != "nonfraction":
                self.handle_endtag(tag)

    def handle_endtag(self, tag: str) -> None:
        local = tag.rsplit(":", 1)[-1]
        if self._numbers:
            if local == "nonfraction":
                pending = self._numbers[-1]
                if pending.depth:
                    pending.depth -= 1
                else:
                    self._numbers.pop()
                    self.raw_facts.append((pending.attrs, "".join(pending.text)))
            return
        if self._capture == local:
            self._end_capture(local, "".join(self._buffer).strip())
        elif local == "context" and self._context is not None:
            self.contexts[self._context[0]] = self._context[1]
            self._context = None
        elif local == "unit":
            self._unit = None

    def handle_data(self, data: str) -> None:
        if self._numbers:
            self._numbers[-1].text.append(data)
        elif self._capture is not None:
            self._buffer.append(data)

    # -- helpers -------------------------------------------------------------------------------

    def _start_capture(self, local: str) -> None:
        self._capture, self._buffer = local, []

    def _end_capture(self, local: str, text: str) -> None:
        self._capture = None
        if local == "measure" and self._unit is not None:
            self.units[self._unit].append(text)
        elif self._context is not None:
            context = self._context[1]
            if local in ("explicitmember", "typedmember") and self._member:
                # A typed member's value is the text of its child element ("1", a name...).
                context.dimensions[self._member] = " ".join(text.split()) or "(typed)"
            elif local in ("startdate", "enddate", "instant"):
                day = _day(text)
                if local == "startdate":
                    context.start = day
                elif local == "enddate":
                    context.end = day
                else:
                    context.instant = day


def _day(text: str) -> date | None:
    try:
        return date.fromisoformat(text.strip()[:10])
    except ValueError:
        return None


def parse_number(text: str, fmt: str = "") -> float | None:
    """The number a tagged figure displays, read with its iXBRL format.

    Returns ``None`` when the text is not a number in that format (the fact is then skipped).

    Example:
        >>> parse_number("1,234.5"), parse_number("1.234,5", "ixt:num-comma-decimal")
        (1234.5, 1234.5)
        >>> parse_number("-", "ixt:fixed-zero"), parse_number("12 345")
        (0.0, 12345.0)
    """
    name = fmt.rsplit(":", 1)[-1].replace("-", "").lower()
    cleaned = text.strip().replace("\xa0", " ")
    if name in ("zerodash", "fixedzero", "nocontent") or cleaned.lower() in _DASHES:
        return 0.0
    if name in ("numcommadecimal", "numspacecomma", "numdotcomma"):
        cleaned = cleaned.replace(".", "").replace(" ", "").replace(",", ".")
    else:
        cleaned = cleaned.replace(",", "").replace(" ", "")
    cleaned = cleaned.strip("()")
    if not re.fullmatch(r"\d+(\.\d+)?", cleaned):
        return None
    return float(cleaned)


def _qname(name: str, namespaces: dict[str, str]) -> str:
    prefix, _, local = name.rpartition(":")
    if not prefix:
        return local
    return f"{_family(namespaces.get(prefix, ''), prefix)}:{local}"


def parse_ixbrl(html: str | bytes) -> list[Fact]:
    """Every numeric fact tagged in an iXBRL document, in full units.

    Facts whose context, unit or displayed number cannot be read are skipped (and logged),
    never guessed.

    Example:
        >>> facts = parse_ixbrl(open("accounts.html", "rb").read())  # doctest: +SKIP
        >>> [f.value for f in facts if f.concept == "uk:Equity" and not f.dimensions]  # doctest: +SKIP
    """
    text = html.decode("utf-8", errors="replace") if isinstance(html, bytes) else html
    reader = _Reader()
    reader.feed(text)
    reader.close()
    namespaces = reader.namespaces
    facts: list[Fact] = []
    skipped = 0
    for attrs, displayed in reader.raw_facts:
        context = reader.contexts.get(attrs.get("contextref", ""))
        measures = reader.units.get(attrs.get("unitref", ""))
        if context is None or not measures:
            skipped += 1
            continue
        end = context.instant or context.end
        if end is None:
            skipped += 1
            continue
        nil = attrs.get("xsi:nil", "").lower() == "true"
        number = None if nil else parse_number(displayed, attrs.get("format", ""))
        if number is None and not nil:
            skipped += 1
            continue
        if number is not None:
            scale = int(attrs.get("scale") or 0)
            number = number * 10**scale if scale >= 0 else number / 10**-scale
            if attrs.get("sign") == "-":
                number = -number
            number += 0.0  # no negative zero
        decimals = attrs.get("decimals", "")
        facts.append(
            Fact(
                concept=_qname(attrs.get("name", ""), namespaces),
                value=number,
                unit="/".join(_qname(m, namespaces) for m in measures),
                decimals=int(decimals) if re.fullmatch(r"-?\d+", decimals) else None,
                period_start=None if context.instant else context.start,
                period_end=end,
                dimensions={
                    _qname(axis, namespaces): _qname(member, namespaces)
                    for axis, member in context.dimensions.items()
                },
            )
        )
    if skipped:
        logger.info("iXBRL: %s tagged figures skipped (unreadable context, unit or number)", skipped)
    return facts
