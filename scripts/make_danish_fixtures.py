"""Regenerate the Danish test fixtures from real reports filed with the Danish Business Authority.

Each report is trimmed to the facts of mapped concepts (``fsa:`` Danish GAAP items, ``ifrs-full:``
IFRS items), the company name, and the contexts and units they use, so fixtures stay small.
Search responses keep only the fields eurofin reads: no names of people (the chair of the
general meeting, board members) end up in the repo.

Usage:
    uv run python scripts/make_danish_fixtures.py
"""

from __future__ import annotations

import gzip
import json
import re
from pathlib import Path
from typing import Any
from xml.etree import ElementTree

import httpx
from defusedxml import ElementTree as defused

from eurofin.concepts import DK_LINE_ITEMS, LINE_ITEMS
from eurofin.sources.virk import SEARCH_URL, USER_AGENT

OUT = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "virk"
# CVR -> closing dates to keep
TARGETS = {
    "38635212": ["2022-03-31", "2023-03-31"],  # Konica Minolta Business Solutions Denmark: company only
    "54562519": ["2023-12-31", "2024-12-31"],  # LEGO A/S: consolidated IFRS (ESEF instance)
    "43407309": ["2025-04-30", "2026-04-30"],  # Iver C. Weilbach Holding: Danish GAAP group from 2025/26
}
KEEP = {c.split(":", 1)[1] for item in (*DK_LINE_ITEMS, *LINE_ITEMS) for c in item.concepts}
KEEP.add("NameOfReportingEntity")
_X = "{http://www.xbrl.org/2003/instance}"
_LINK = "{http://www.xbrl.org/2003/linkbase}"
_DI = "{http://xbrl.org/2006/xbrldi}"
_XMLNS = re.compile(r'xmlns:([\w.-]+)\s*=\s*"([^"]+)"')


def _plain(context: ElementTree.Element) -> bool:
    """No dimension, or only the consolidated/solo one (no typed member such as a board member)."""
    if context.find(f".//{_DI}typedMember") is not None:
        return False
    dims = [m.get("dimension", "") for m in context.iter(f"{_DI}explicitMember")]
    return all(d.endswith(":ConsolidatedSoloDimension") for d in dims)


def trim(text: str) -> str:
    """Keep the facts of kept concepts in plain contexts, and the contexts and units they use.

    Every other element (names of board members and auditors, text blocks...) is dropped.
    """
    for prefix, uri in _XMLNS.findall(text):
        ElementTree.register_namespace(prefix, uri)
    root = defused.fromstring(text.encode("utf-8"))
    contexts = {c.get("id"): c for c in root.findall(f"{_X}context")}
    plain = {cid for cid, c in contexts.items() if _plain(c)}
    used_contexts, used_units = set(), set()
    for child in list(root):
        tag = child.tag if isinstance(child.tag, str) else ""
        if tag.startswith((_X, _LINK)):
            continue
        local = tag.rpartition("}")[2]
        if local in KEEP and child.get("contextRef") in plain:
            used_contexts.add(child.get("contextRef"))
            used_units.add(child.get("unitRef"))
        else:
            root.remove(child)
    for child in list(root):
        unused_context = child.tag == f"{_X}context" and child.get("id") not in used_contexts
        unused_unit = child.tag == f"{_X}unit" and child.get("id") not in used_units
        if unused_context or unused_unit:
            root.remove(child)
    ElementTree.indent(root, space=" ")
    out = ElementTree.tostring(root, encoding="unicode", xml_declaration=True) + "\n"
    # Dimension values are QNames in text ("c:ConsolidatedMember"): keep every declaration of the
    # original, even those no remaining tag uses (the serializer would drop them).
    root_tag = out[: out.index(">", out.index("<xbrli:xbrl")) + 1]
    declared = dict(_XMLNS.findall(root_tag))
    missing = "".join(
        f' xmlns:{prefix}="{uri}"'
        for prefix, uri in dict(_XMLNS.findall(text)).items()
        if prefix not in declared
    )
    return out.replace("<xbrli:xbrl", "<xbrli:xbrl" + missing, 1)


def fetch(http: httpx.Client, url: str) -> str:
    raw = http.get(url).raise_for_status().content
    return (gzip.decompress(raw) if raw[:2] == b"\x1f\x8b" else raw).decode("utf-8")


def public_fields(source: dict[str, Any]) -> dict[str, Any]:
    return {
        "cvrNummer": source["cvrNummer"],
        "omgoerelse": source.get("omgoerelse", False),
        "offentliggoerelsestype": source.get("offentliggoerelsestype"),
        "regnskab": {"regnskabsperiode": source["regnskab"]["regnskabsperiode"]},
        "offentliggoerelsesTidspunkt": source["offentliggoerelsesTidspunkt"],
        "dokumenter": source["dokumenter"],
    }


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    with httpx.Client(timeout=300, headers={"User-Agent": USER_AGENT}) as http:
        for cvr, ends in TARGETS.items():
            hits = http.get(SEARCH_URL, params={"q": f"cvrNummer:{cvr}", "size": 500}).json()["hits"]["hits"]
            kept = []
            for hit in hits:
                source = hit["_source"]
                end = (source.get("regnskab") or {}).get("regnskabsperiode", {}).get("slutDato", "")[:10]
                if end not in ends:
                    continue
                kept.append({"_source": public_fields(source)})
                for doc in source["dokumenter"]:
                    if doc["dokumentMimeType"] != "application/xml":
                        continue
                    suffix = {"AARSRAPPORT": "", "AARSRAPPORT_ESEF": "-esef"}.get(doc["dokumentType"])
                    if suffix is None:
                        continue
                    path = OUT / f"{cvr}-{end.replace('-', '')}{suffix}.xml"
                    path.write_text(trim(fetch(http, doc["dokumentUrl"])), encoding="utf-8")
                    print(path.name, path.stat().st_size)
            search = {"hits": {"total": len(kept), "hits": kept}}
            (OUT / f"search-{cvr}.json").write_text(json.dumps(search, indent=1) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
