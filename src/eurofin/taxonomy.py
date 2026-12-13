"""Presentation and labels of an ESEF filing: how the company laid out its statements.

An ESEF package is a zip holding the report (tens of MB) and a small extension taxonomy.
Only two kinds of files are needed here, read with HTTP range requests:

- ``*_pre.xml``: the presentation linkbase, one tree per statement ("role"): which concepts,
  in which order, at which depth, and with which label role (total, negated...).
- ``*_lab-*.xml``: the company's labels (its own concepts, and overrides of IFRS ones).

Labels of standard IFRS concepts come from the IFRS Foundation's taxonomy, downloaded once
per taxonomy version and cached.
"""

from __future__ import annotations

import io
import logging
import re
import zipfile
from collections import defaultdict
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any
from xml.etree.ElementTree import Element

import httpx
from defusedxml import ElementTree

from eurofin.cache import DiskCache

if TYPE_CHECKING:
    from eurofin.sources.xbrl_filings import XbrlFilingsClient

logger = logging.getLogger(__name__)

XLINK = "{http://www.w3.org/1999/xlink}"
XML_LANG = "{http://www.w3.org/XML/1998/namespace}lang"
LINK = "{http://www.xbrl.org/2003/linkbase}"
IFRS_LABELS_URL = "https://xbrl.ifrs.org/taxonomy/{v}/full_ifrs/labels/lab_full_ifrs-en_{v}.xml"
_BLOCK = 64 * 1024  # bytes per range request
_ABSTRACT = re.compile(r"Abstract\d*$")  # companies number duplicates: "ProfitLossAbstract1"
_SKIPPED_SUFFIXES = ("Table", "Axis", "Member", "Domain", "LineItems")


@dataclass(frozen=True, slots=True)
class Node:
    """One line of a presented statement."""

    concept: str  # "ifrs-full:Revenue" (prefix as in the xBRL-JSON report)
    depth: int
    label_role: str  # "label", "totalLabel", "negatedLabel", "periodStartLabel"...

    @property
    def abstract(self) -> bool:
        """Heading without a value (e.g. "Assets [abstract]")."""
        return _ABSTRACT.search(self.concept) is not None


@dataclass(frozen=True, slots=True)
class Role:
    """One presentation tree (a statement, a note table...)."""

    uri: str
    nodes: tuple[Node, ...]

    def concepts(self) -> set[str]:
        """Every concept of the tree."""
        return {n.concept for n in self.nodes}


class RemoteFile(io.RawIOBase):
    """A read-only, seekable view of a remote file, fetched in 64 KB blocks on demand."""

    def __init__(self, client: XbrlFilingsClient, path: str) -> None:
        self._client = client
        self._path = path
        self._blocks: dict[int, bytes] = {}
        self._pos = 0
        first, self._size = client.read_range(path, 0, _BLOCK - 1)
        self._blocks[0] = first

    def readable(self) -> bool:
        return True

    def seekable(self) -> bool:
        return True

    def tell(self) -> int:
        return self._pos

    def seek(self, offset: int, whence: int = io.SEEK_SET) -> int:
        base = {io.SEEK_SET: 0, io.SEEK_CUR: self._pos, io.SEEK_END: self._size}[whence]
        self._pos = max(0, base + offset)
        return self._pos

    def readinto(self, buffer: Any) -> int:
        wanted = min(len(buffer), max(0, self._size - self._pos))
        out = bytearray()
        while len(out) < wanted:
            index, offset = divmod(self._pos + len(out), _BLOCK)
            if index not in self._blocks:
                start = index * _BLOCK
                self._blocks[index], _ = self._client.read_range(self._path, start, start + _BLOCK - 1)
            out += self._blocks[index][offset : offset + wanted - len(out)]
        buffer[: len(out)] = out
        self._pos += len(out)
        return len(out)


def read_package_files(client: XbrlFilingsClient, package_url: str) -> dict[str, bytes]:
    """Return the presentation and label linkbases of a filing package (not the report).

    Example:
        >>> files = read_package_files(XbrlFilingsClient(), "/.../report.zip")  # doctest: +SKIP
        >>> sorted(files)  # doctest: +SKIP
        ['.../vinci-2024-12-31_lab-en.xml', '.../vinci-2024-12-31_pre.xml']
    """
    with zipfile.ZipFile(RemoteFile(client, package_url)) as package:
        names = [n for n in package.namelist() if re.search(r"[_-](pre|lab(-[a-z]{2})?)\.xml$", n, re.I)]
        return {name: package.read(name) for name in names}


def _xml(data: bytes) -> Element:
    root: Element = ElementTree.fromstring(data)
    return root


def _local_name(href: str) -> str:
    """``"x.xsd#ifrs-full_Revenue"`` -> ``"Revenue"`` (ids are ``prefix_Name``)."""
    fragment = href.rpartition("#")[2]
    return fragment.split("_", 1)[1] if "_" in fragment else fragment


def _qname(href: str, known: dict[str, str]) -> str:
    """Concept name as in the xBRL-JSON report: ``ifrs-full:Revenue``, ``VINCI:Ebit``..."""
    fragment = href.rpartition("#")[2]
    if fragment.startswith("ifrs-full_"):
        return "ifrs-full:" + fragment[len("ifrs-full_") :]
    local = _local_name(href)
    prefix = fragment.split("_", 1)[0] if "_" in fragment else "ext"
    return known.get(local, f"{prefix}:{local}")


def parse_presentation(data: bytes, known: dict[str, str]) -> list[Role]:
    """Parse a presentation linkbase into ordered trees.

    Args:
        data: The ``*_pre.xml`` file.
        known: Local name -> full concept name of the report's facts, to name extension
            concepts with the report's prefix.
    """
    roles = []
    for link in _xml(data).iter(f"{LINK}presentationLink"):
        locs = {
            loc.get(f"{XLINK}label"): _qname(loc.get(f"{XLINK}href", ""), known)
            for loc in link.iter(f"{LINK}loc")
        }
        children: dict[str, list[tuple[float, str, str]]] = defaultdict(list)
        targets = set()
        for arc in link.iter(f"{LINK}presentationArc"):
            parent, child = arc.get(f"{XLINK}from", ""), arc.get(f"{XLINK}to", "")
            role = (arc.get("preferredLabel") or "label").rpartition("/")[2]
            children[parent].append((float(arc.get("order") or 0), child, role))
            targets.add(child)
        nodes: list[Node] = []
        roots = [label for label in locs if label not in targets and label in children]
        for root in roots:
            _walk(root, 0, "label", frozenset(), locs, children, nodes)
        if nodes:
            roles.append(Role(link.get(f"{XLINK}role", ""), tuple(nodes)))
    return roles


def _walk(
    label: str,
    depth: int,
    label_role: str,
    seen: frozenset[str],
    locs: dict[str | None, str],
    children: dict[str, list[tuple[float, str, str]]],
    nodes: list[Node],
) -> None:
    """Depth-first walk of a presentation tree, in arc order; dimension scaffolding is skipped."""
    concept = locs.get(label)
    if concept is None or label in seen:
        return
    skipped = concept.endswith(_SKIPPED_SUFFIXES)
    if not skipped:
        nodes.append(Node(concept, depth, label_role))
    for _, child, role in sorted(children.get(label, [])):
        _walk(child, depth if skipped else depth + 1, role, seen | {label}, locs, children, nodes)


def parse_labels(data: bytes, known: dict[str, str]) -> dict[str, dict[str, str]]:
    """Parse a label linkbase: ``{concept: {label role: text}}`` (one language per file)."""
    root = _xml(data)
    labels: dict[str, dict[str, str]] = defaultdict(dict)
    for link in root.iter(f"{LINK}labelLink"):
        locs = {
            loc.get(f"{XLINK}label"): _qname(loc.get(f"{XLINK}href", ""), known)
            for loc in link.iter(f"{LINK}loc")
        }
        texts: dict[str, list[tuple[str, str]]] = defaultdict(list)
        for label in link.iter(f"{LINK}label"):
            role = label.get(f"{XLINK}role", "label").rpartition("/")[2]
            texts[label.get(f"{XLINK}label", "")].append((role, " ".join((label.text or "").split())))
        for arc in link.iter(f"{LINK}labelArc"):
            concept = locs.get(arc.get(f"{XLINK}from"))
            if concept is not None:
                for role, text in texts.get(arc.get(f"{XLINK}to", ""), []):
                    labels[concept].setdefault(role, text)
    return dict(labels)


def ifrs_labels(
    version: str, *, cache: DiskCache | None = None, http: httpx.Client | None = None
) -> dict[str, dict[str, str]]:
    """English labels of the IFRS taxonomy ``version`` (e.g. ``"2022-03-24"``), cached.

    Returns ``{}`` if the taxonomy cannot be downloaded (labels then fall back to the
    concept names).
    """
    cache = cache or DiskCache()
    key = f"ifrs-labels-{version}"
    cached = cache.get(key)
    if cached is not None:
        return dict(cached["labels"])
    client = http or httpx.Client(timeout=120, follow_redirects=True)
    try:
        resp = client.get(IFRS_LABELS_URL.format(v=version))
        resp.raise_for_status()
        labels = parse_labels(resp.content, {})
    except (httpx.HTTPError, ElementTree.ParseError) as exc:
        logger.warning("IFRS taxonomy labels %s unavailable: %s", version, exc)
        return {}
    cache.set(key, {"labels": labels})
    return labels


def humanize(concept: str) -> str:
    """Readable label from a concept name, when no label is published.

    Example:
        >>> humanize("ifrs-full:CashAndCashEquivalents")
        'Cash and cash equivalents'
    """
    words = re.sub(
        r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", " ", concept.rpartition(":")[2]
    ).split()
    text = " ".join(w if w.isupper() and len(w) > 1 else w.lower() for w in words)
    return text[:1].upper() + text[1:]


_SUFFIX = re.compile(r"\s*\[(abstract|text block|line items|member|axis|table)\]\s*$", re.I)


def label_for(concept: str, role: str, *sources: dict[str, dict[str, str]]) -> str:
    """Best label: the preferred role in each source, then the standard label, then the name.

    Example:
        >>> label_for("ifrs-full:Assets", "totalLabel", {"ifrs-full:Assets": {"label": "Assets"}})
        'Assets'
    """
    for wanted in (role, "terseLabel", "label"):
        for source in sources:
            text = source.get(concept, {}).get(wanted)
            if text:
                text = _SUFFIX.sub("", text)
                # Some companies label their own concepts "GrossFinanceCosts": split the words.
                return humanize(text) if " " not in text and len(text) > 12 else text
    return humanize(concept)
