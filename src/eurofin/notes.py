"""Text of an annual report: the notes and policies tagged as text blocks in ESEF reports.

Since 2022, ESEF reports tag each note to the consolidated statements as a whole ("text
block"), e.g. ``ifrs-full:DisclosureOfIncomeTaxExplanatory``. This module reads them from the
xBRL-JSON report as HTML and plain text.
"""

from __future__ import annotations

import html as html_lib
import re
import unicodedata
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from functools import cached_property
from html.parser import HTMLParser
from typing import Any, overload

import pandas as pd

from eurofin.taxonomy import humanize

# Short facts describing the entity (no period in the report), by readable name.
ENTITY_CONCEPTS: dict[str, str] = {
    "name": "ifrs-full:NameOfReportingEntityOrOtherMeansOfIdentification",
    "legal_form": "ifrs-full:LegalFormOfEntity",
    "registered_office": "ifrs-full:AddressOfRegisteredOfficeOfEntity",
    "domicile": "ifrs-full:DomicileOfEntity",
    "country_of_incorporation": "ifrs-full:CountryOfIncorporation",
    "principal_place_of_business": "ifrs-full:PrincipalPlaceOfBusiness",
    "activities": "ifrs-full:DescriptionOfNatureOfEntitysOperationsAndPrincipalActivities",
    "parent": "ifrs-full:NameOfParentEntity",
    "ultimate_parent": "ifrs-full:NameOfUltimateParentOfGroup",
}

_BLOCK_TAGS = {
    "div",
    "p",
    "br",
    "tr",
    "li",
    "ul",
    "ol",
    "table",
    "h1",
    "h2",
    "h3",
    "h4",
    "h5",
    "h6",
    "section",
}
_CELL_TAGS = {"td", "th"}
_HIDDEN_TAGS = {"style", "script"}
_SPACES = re.compile(r"[ \t\r\f\v\xa0  ]+")


_VOID_TAGS = {"br", "img", "hr", "input", "meta", "link", "col", "wbr"}
# Reports converted from PDF place each line with CSS instead of block elements.
_BLOCK_STYLE = re.compile(r"position:\s*absolute|clear:|display:\s*(block|table-row|flex)", re.I)


class _TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._hidden = 0
        self._open: list[tuple[str, bool]] = []  # (tag, ends a line when closed)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in _HIDDEN_TAGS:
            self._hidden += 1
        if tag == "br":
            self.parts.append("\n")
            return
        if tag in _VOID_TAGS:
            return
        style = next((v or "" for k, v in attrs if k == "style"), "")
        block = tag in _BLOCK_TAGS or bool(_BLOCK_STYLE.search(style))
        if block:
            self.parts.append("\n")
        elif tag in _CELL_TAGS:
            self.parts.append(" | ")
        self._open.append((tag, block))

    def handle_endtag(self, tag: str) -> None:
        if tag in _HIDDEN_TAGS:
            self._hidden = max(0, self._hidden - 1)
        # Close up to the matching tag (HTML fragments are not always well formed).
        for index in range(len(self._open) - 1, -1, -1):
            if self._open[index][0] == tag:
                if any(block for _, block in self._open[index:]):
                    self.parts.append("\n")
                del self._open[index:]
                break

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "br":
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if not self._hidden:
            self.parts.append(data)


def html_to_text(markup: str) -> str:
    """Plain text of an HTML fragment: one line per block, table cells separated by ``|``.

    Example:
        >>> html_to_text("<div>Income tax</div><table><tr><td>2025</td><td>(2 661)</td></tr></table>")
        'Income tax\\n2025 | (2 661)'
    """
    # NFKC turns typographic ligatures ("ﬁ") and odd spaces into plain characters.
    if "<" not in markup:
        return _SPACES.sub(" ", unicodedata.normalize("NFKC", html_lib.unescape(markup))).strip()
    parser = _TextExtractor()
    parser.feed(markup)
    parser.close()
    text = unicodedata.normalize("NFKC", "".join(parser.parts))
    lines = (_SPACES.sub(" ", raw).strip().strip("|").strip() for raw in text.split("\n"))
    return "\n".join(line for line in lines if line)


_TITLE_PREFIXES = ("Disclosure of ", "Description of ")


def note_title(concept: str) -> str:
    """Readable title of a text-block concept.

    Example:
        >>> note_title("ifrs-full:DisclosureOfIncomeTaxExplanatory")
        'Income tax'
        >>> note_title("ifrs-full:DescriptionOfAccountingPolicyForIncomeTaxExplanatory")
        'Accounting policy for income tax'
    """
    text = humanize(concept)
    for prefix in _TITLE_PREFIXES:
        if text.startswith(prefix):
            text = text[len(prefix) :]
            break
    text = re.sub(r"\s+explanatory$", "", text)
    text = re.sub(r"\b([Ee])ntitys\b", r"\1ntity's", text)
    return text[:1].upper() + text[1:]


@dataclass(frozen=True)
class Note:
    """One text block of an annual report.

    Attributes:
        concept: XBRL concept that tags the block, e.g. ``"ifrs-full:DisclosureOfIncomeTaxExplanatory"``;
            a company's own concepts keep their prefix (``"VINCI:DisclosureOfClimateRisk"``).
        title: Readable title derived from the concept, e.g. ``"Income tax"``.
        html: The block as tagged in the report (XHTML).
        language: Language of the text, e.g. ``"fr"``, when the report states it.

    Example:
        >>> note = Note("ifrs-full:DisclosureOfIncomeTaxExplanatory", "Income tax", "<p>Tax</p>", "en")
        >>> note.text
        'Tax'
    """

    concept: str
    title: str
    html: str
    language: str | None = None

    @cached_property
    def text(self) -> str:
        """The block as plain text (tables flattened, cells separated by ``|``)."""
        return html_to_text(self.html)

    @property
    def is_extension(self) -> bool:
        """True for a company's own concept (not in the IFRS taxonomy)."""
        return not self.concept.startswith("ifrs-full:")

    @property
    def is_policy(self) -> bool:
        """True for an accounting-policy block."""
        return "AccountingPolic" in self.concept

    def __str__(self) -> str:
        return f"{self.title}\n\n{self.text}"

    def __repr__(self) -> str:
        return f"<Note {self.title!r} ({self.concept}, {len(self.text):,} characters)>"

    def _repr_html_(self) -> str:
        return (
            f"<div><b>{html_lib.escape(self.title)}</b> <code>{html_lib.escape(self.concept)}</code>"
            f'<pre style="white-space:pre-wrap">{html_lib.escape(self.text)}</pre></div>'
        )


def _words(text: str) -> list[str]:
    return re.findall(r"\w+", text.lower())


class Notes:
    """The text blocks of an annual report, in report order.

    Index by position, or by a title or concept (``notes["income tax"]``). :meth:`search`
    filters by words of the title, or of the text with ``in_text=True``.

    Example:
        >>> notes = Company("Vinci").filings()[0].notes()  # doctest: +SKIP
        >>> notes.to_df().head()  # doctest: +SKIP
        >>> print(notes["income tax"].text[:200])  # doctest: +SKIP
    """

    def __init__(self, notes: Iterable[Note], *, company: str = "", fiscal_year: int | None = None) -> None:
        self._notes = list(notes)
        self.company = company
        self.fiscal_year = fiscal_year

    def __len__(self) -> int:
        return len(self._notes)

    def __iter__(self) -> Iterator[Note]:
        return iter(self._notes)

    @overload
    def __getitem__(self, key: int) -> Note: ...
    @overload
    def __getitem__(self, key: str) -> Note: ...
    def __getitem__(self, key: int | str) -> Note:
        if isinstance(key, int):
            return self._notes[key]
        wanted = key.strip().lower()
        for note in self._notes:
            if note.concept.lower() == wanted or note.concept.rpartition(":")[2].lower() == wanted:
                return note
        for note in self._notes:
            if note.title.lower() == wanted:
                return note
        found = self.search(key)
        if found:
            return found[0]
        raise KeyError(f"No note matches {key!r}. Titles: {', '.join(n.title for n in self._notes[:15])}...")

    def search(self, query: str, *, in_text: bool = False) -> Notes:
        """Notes whose title (or text, with ``in_text=True``) contains every word of ``query``.

        Titles that match best come first: the shortest title wins, so ``"income tax"``
        gives the income tax note before the accounting policy for income tax.

        Example:
            >>> notes.search("goodwill")  # doctest: +SKIP
        """
        words = _words(query)
        if not words:
            return Notes(self._notes, company=self.company, fiscal_year=self.fiscal_year)

        def matches(note: Note) -> bool:
            haystack = set(_words(note.title))
            if all(w in haystack or any(h.startswith(w) for h in haystack) for w in words):
                return True
            if in_text:
                text = note.text.lower()
                return all(w in text for w in words)
            return False

        hits = [n for n in self._notes if matches(n)]
        hits.sort(key=lambda n: (not set(words) <= set(_words(n.title)), n.is_policy, len(n.title)))
        return Notes(hits, company=self.company, fiscal_year=self.fiscal_year)

    def to_df(self) -> pd.DataFrame:
        """One row per note: title, concept, language, length of the text.

        Example:
            >>> notes.to_df().columns.tolist()  # doctest: +SKIP
            ['title', 'concept', 'language', 'characters']
        """
        return pd.DataFrame(
            [
                {"title": n.title, "concept": n.concept, "language": n.language, "characters": len(n.text)}
                for n in self._notes
            ],
            columns=["title", "concept", "language", "characters"],
        )

    def __repr__(self) -> str:
        head = f"<Notes {self.company} {self.fiscal_year or ''}".rstrip() + f": {len(self)} text blocks>"
        lines = [f"  {i:>3}  {n.title}" for i, n in enumerate(self._notes)]
        return "\n".join([head, *lines])

    def _repr_html_(self) -> str:
        title = html_lib.escape(f"{self.company} {self.fiscal_year or ''}".strip())
        return f"<div><b>{title}</b> — {len(self)} text blocks</div>" + self.to_df().to_html(index=True)


def notes_from_report(report: dict[str, Any], *, company: str = "", fiscal_year: int | None = None) -> Notes:
    """Text blocks of an xBRL-JSON report: text facts with no unit and no dimension.

    Short descriptive facts (name, address...) are left to :func:`entity_info_from_report`, as
    are footnotes (``xbrl:note``). A concept tagged twice keeps its first block.

    Example:
        >>> report = {"facts": {"f1": {"value": "<p>Tax</p>", "dimensions": {
        ...     "concept": "ifrs-full:DisclosureOfIncomeTaxExplanatory", "language": "en"}}}}
        >>> [n.title for n in notes_from_report(report)]
        ['Income tax']
    """
    entity = set(ENTITY_CONCEPTS.values())
    seen: set[str] = set()
    notes: list[Note] = []
    for raw in report.get("facts", {}).values():
        dims = raw.get("dimensions", {})
        concept = dims.get("concept")
        value = raw.get("value")
        if not concept or not isinstance(value, str) or "unit" in dims:
            continue
        if concept == "xbrl:note" or concept in entity or concept in seen:
            continue
        if set(dims) - {"concept", "entity", "period", "language"}:
            continue  # dimensional text (per segment...): not a note of the report
        if not _is_text_block(concept, value):
            continue
        seen.add(concept)
        notes.append(Note(concept, note_title(concept), value, dims.get("language")))
    return Notes(notes, company=company, fiscal_year=fiscal_year)


def _is_text_block(concept: str, value: str) -> bool:
    """A note or policy: tagged as a text block, or long text (short ones are labels, codes...)."""
    name = concept.rpartition(":")[2]
    return "Explanatory" in name or "<" in value or len(value) >= 200


_FINAL_STOP = re.compile(r"(?<=[^\W\d_A-Z]{2})\.\s*$")


def entity_info_from_report(report: dict[str, Any]) -> dict[str, str]:
    """Short facts describing the entity: name, legal form, registered office, activities...

    Keys are those of :data:`ENTITY_CONCEPTS`; facts the report does not tag are absent.

    Example:
        >>> entity_info_from_report({"facts": {"f": {"value": " VINCI", "dimensions": {
        ...     "concept": "ifrs-full:NameOfReportingEntityOrOtherMeansOfIdentification"}}}})
        {'name': 'VINCI'}
    """
    by_concept = {concept: key for key, concept in ENTITY_CONCEPTS.items()}
    info: dict[str, str] = {}
    for raw in report.get("facts", {}).values():
        dims = raw.get("dimensions", {})
        key = by_concept.get(dims.get("concept", ""))
        value = raw.get("value")
        if (
            key
            and key not in info
            and isinstance(value, str)
            and not set(dims)
            - {
                "concept",
                "entity",
                "period",
                "language",
            }
        ):
            text = html_to_text(value)
            if key != "activities":
                text = _FINAL_STOP.sub("", text)  # "France." but not "N.V."
            if text:
                info[key] = text
    return dict(sorted(info.items(), key=lambda kv: list(ENTITY_CONCEPTS).index(kv[0])))
