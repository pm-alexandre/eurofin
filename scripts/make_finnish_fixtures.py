"""Regenerate the Finnish test fixtures from the Finnish Trade Register's open data (PRH).

Each statement is trimmed to the facts of mapped accounting codes (plus the few codes the sign
convention check adds up), the company name and dates, and the contexts and units they use.
The name search fixture keeps only the company's own record and the fields eurofin reads.

Usage:
    uv run python scripts/make_finnish_fixtures.py
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any
from xml.etree import ElementTree

import httpx
from defusedxml import ElementTree as defused

from eurofin.concepts import FI_LINE_ITEMS
from eurofin.sources.prh import USER_AGENT, XBRL_API, YTJ_API

OUT = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "prh"
# Business ID -> closing dates to keep
TARGETS = {
    # Suomen ympäristöopisto SYKLI Oy: expenses negative in 2023-2024, positive in 2025
    "0681365-1": ["2023-12-31", "2024-12-31", "2025-12-31"],
}
SEARCH = ("sykli", "0681365-1")
KEEP_CODES = {c.split(":", 1)[1] for item in FI_LINE_ITEMS for c in item.concepts} | {"x48", "x4"}
KEEP_TEXT = {"si168", "di120", "di121"}  # name, first and last day of the financial year
_X = "{http://www.xbrl.org/2003/instance}"
_LINK = "{http://www.xbrl.org/2003/linkbase}"
_DI = "{http://xbrl.org/2006/xbrldi}"
_XMLNS = re.compile(r'xmlns:([\w.-]+)\s*=\s*"([^"]+)"')


def _code(context: ElementTree.Element) -> str | None:
    """The accounting code of a context with only that dimension (no prior-year comparative)."""
    members = list(context.iter(f"{_DI}explicitMember"))
    if not members:
        return ""
    if len(members) == 1 and members[0].get("dimension") == "fi_dim:MCY":
        return (members[0].text or "").split(":")[-1]
    return None


def trim(text: str) -> str:
    """Keep the facts of kept codes and texts, and the contexts and units they use."""
    for prefix, uri in _XMLNS.findall(text):
        ElementTree.register_namespace(prefix, uri)
    root = defused.fromstring(text.encode("utf-8"))
    codes = {c.get("id"): _code(c) for c in root.findall(f"{_X}context")}
    used_contexts, used_units = set(), set()
    for child in list(root):
        tag = child.tag if isinstance(child.tag, str) else ""
        if tag.startswith((_X, _LINK)):
            continue
        local = tag.rpartition("}")[2]
        code = codes.get(child.get("contextRef"))
        keep = (local in KEEP_TEXT and code == "") or (child.get("unitRef") and code in KEEP_CODES)
        if keep:
            used_contexts.add(child.get("contextRef"))
            if child.get("unitRef"):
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
    # Dimension values are QNames in text ("fi_MC:x673"): keep every declaration of the original.
    start = out.index("<", out.index("?>") + 2)
    root_tag = out[start : out.index(">", start) + 1]
    declared = dict(_XMLNS.findall(root_tag))
    missing = "".join(
        f' xmlns:{prefix}="{uri}"'
        for prefix, uri in dict(_XMLNS.findall(text)).items()
        if prefix not in declared
    )
    tag_name = root_tag.split()[0].rstrip(">")
    return out.replace(tag_name, tag_name + missing, 1)


def public_record(record: dict[str, Any]) -> dict[str, Any]:
    keep = ("businessId", "names", "mainBusinessLine", "companyForms", "addresses", "endDate")
    return {k: record[k] for k in keep if k in record}


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    with httpx.Client(timeout=300, headers={"User-Agent": USER_AGENT}) as http:
        for business_id, ends in TARGETS.items():
            listing = http.get(
                f"{XBRL_API}/financials", params={"businessId": business_id}
            ).raise_for_status()
            kept = [f for f in listing.json()["financials"] if f["financialDate"] in ends]
            listing_path = OUT / f"financials-{business_id}.json"
            listing_path.write_text(
                json.dumps({"totalResults": len(kept), "financials": kept}, indent=1) + "\n", encoding="utf-8"
            )
            for end in ends:
                params = {"businessId": business_id, "financialDate": end}
                text = http.get(f"{XBRL_API}/financial", params=params).raise_for_status().text
                path = OUT / f"{business_id}-{end.replace('-', '')}.xml"
                path.write_text(trim(text), encoding="utf-8")
                print(path.name, path.stat().st_size)
        name, business_id = SEARCH
        companies = (
            http.get(f"{YTJ_API}/companies", params={"name": name}).raise_for_status().json()["companies"]
        )
        own = [public_record(c) for c in companies if c["businessId"]["value"] == business_id]
        (OUT / f"ytj-{name}.json").write_text(
            json.dumps({"totalResults": len(own), "companies": own}, indent=1, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )


if __name__ == "__main__":
    main()
