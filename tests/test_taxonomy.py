"""Parsing of presentation and label linkbases (small hand-written linkbases, offline)."""

from __future__ import annotations

import io
import zipfile

import httpx

from eurofin.cache import DiskCache
from eurofin.sources.xbrl_filings import XbrlFilingsClient
from eurofin.taxonomy import Node, humanize, label_for, parse_labels, parse_presentation, read_package_files

NS = (
    'xmlns:link="http://www.xbrl.org/2003/linkbase" xmlns:xlink="http://www.w3.org/1999/xlink" '
    'xmlns:xml="http://www.w3.org/XML/1998/namespace"'
)
IFRS = "https://xbrl.ifrs.org/taxonomy/2022-03-24/full_ifrs/full_ifrs-cor_2022-03-24.xsd"


def loc(label: str, href: str) -> str:
    return f'<link:loc xlink:type="locator" xlink:label="{label}" xlink:href="{href}"/>'


def arc(parent: str, child: str, order: int, preferred: str | None = None) -> str:
    pref = f' preferredLabel="http://www.xbrl.org/2009/role/{preferred}"' if preferred else ""
    return (
        f'<link:presentationArc xlink:type="arc" xlink:from="{parent}" xlink:to="{child}" '
        f'order="{order}"{pref}/>'
    )


PRESENTATION = f"""<?xml version="1.0" encoding="utf-8"?>
<link:linkbase {NS}>
 <link:presentationLink xlink:type="extended" xlink:role="https://acme.example/role/CompteDeResultat">
  {loc("root", IFRS + "#ifrs-full_IncomeStatementAbstract")}
  {loc("table", IFRS + "#ifrs-full_StatementTable")}
  {loc("items", IFRS + "#ifrs-full_LineItems")}
  {loc("rev", IFRS + "#ifrs-full_Revenue")}
  {loc("cost", IFRS + "#ifrs-full_CostOfSales")}
  {loc("ebit", "acme-2024.xsd#acme_Ebit")}
  {loc("head", "acme-2024.xsd#acme_ProfitAbstract1")}
  {loc("pl", IFRS + "#ifrs-full_ProfitLoss")}
  {arc("root", "table", 1)}
  {arc("table", "items", 1)}
  {arc("items", "cost", 2, "negatedLabel")}
  {arc("items", "rev", 1)}
  {arc("items", "head", 3)}
  {arc("head", "ebit", 1, "totalLabel")}
  {arc("head", "pl", 2, "totalLabel")}
 </link:presentationLink>
</link:linkbase>"""

LABELS = f"""<?xml version="1.0" encoding="utf-8"?>
<link:linkbase {NS}>
 <link:labelLink xlink:type="extended" xlink:role="http://www.xbrl.org/2003/role/link">
  {loc("l_ebit", "acme-2024.xsd#acme_Ebit")}
  <link:label xlink:type="resource" xlink:label="t_ebit" xml:lang="en"
    xlink:role="http://www.xbrl.org/2003/role/label">OperatingProfitBeforeOneOffs</link:label>
  <link:labelArc xlink:type="arc" xlink:from="l_ebit" xlink:to="t_ebit"/>
  {loc("l_rev", IFRS + "#ifrs-full_Revenue")}
  <link:label xlink:type="resource" xlink:label="t_rev" xml:lang="en"
    xlink:role="http://www.xbrl.org/2003/role/label">Revenue  [abstract]</link:label>
  <link:label xlink:type="resource" xlink:label="t_rev2" xml:lang="en"
    xlink:role="http://www.xbrl.org/2003/role/totalLabel">Total revenue</link:label>
  <link:labelArc xlink:type="arc" xlink:from="l_rev" xlink:to="t_rev"/>
  <link:labelArc xlink:type="arc" xlink:from="l_rev" xlink:to="t_rev2"/>
 </link:labelLink>
</link:linkbase>"""


def test_presentation_follows_arc_order_and_skips_dimension_scaffolding() -> None:
    (role,) = parse_presentation(PRESENTATION.encode(), {"Ebit": "ACME:Ebit"})
    assert role.uri.endswith("CompteDeResultat")
    assert list(role.nodes) == [
        Node("ifrs-full:IncomeStatementAbstract", 0, "label"),
        Node("ifrs-full:Revenue", 1, "label"),  # order 1 before order 2, whatever the file order
        Node("ifrs-full:CostOfSales", 1, "negatedLabel"),
        Node("acme:ProfitAbstract1", 1, "label"),
        Node("ACME:Ebit", 2, "totalLabel"),  # named as in the report's facts
        Node("ifrs-full:ProfitLoss", 2, "totalLabel"),
    ]


def test_numbered_abstract_concepts_are_headings() -> None:
    assert Node("acme:ProfitAbstract1", 1, "label").abstract
    assert Node("ifrs-full:IncomeStatementAbstract", 0, "label").abstract
    assert not Node("ifrs-full:ProfitLoss", 0, "label").abstract


def test_labels_prefer_the_presentation_role_then_fall_back() -> None:
    company = parse_labels(LABELS.encode(), {"Ebit": "ACME:Ebit"})
    standard = {"ifrs-full:CostOfSales": {"label": "Cost of sales"}}
    assert label_for("ifrs-full:Revenue", "totalLabel", company, standard) == "Total revenue"
    assert label_for("ifrs-full:Revenue", "label", company, standard) == "Revenue"  # "[abstract]" dropped
    assert label_for("ifrs-full:CostOfSales", "negatedLabel", company, standard) == "Cost of sales"
    # A company "label" that is just a concept name is made readable.
    assert label_for("ACME:Ebit", "label", company) == "Operating profit before one offs"
    assert label_for("ifrs-full:NoLabelAnywhere", "label") == "No label anywhere"


def test_humanize_keeps_acronyms() -> None:
    assert (
        humanize("ifrs-full:IncomeTaxExpenseContinuingOperations")
        == "Income tax expense continuing operations"
    )
    assert humanize("acme:EBITDAAdjusted") == "EBITDA adjusted"


def test_only_linkbases_are_read_from_the_package() -> None:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as package:
        package.writestr("acme/reports/acme-2024.xhtml", b"x" * 300_000)  # never downloaded
        package.writestr("acme/www.acme.example/acme-2024_pre.xml", PRESENTATION.encode())
        package.writestr("acme/www.acme.example/acme-2024_lab-en.xml", LABELS.encode())
    data = buffer.getvalue()
    requested: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        first, last = (int(x) for x in request.headers["Range"].removeprefix("bytes=").split("-"))
        requested.append(request.headers["Range"])
        body = data[first : last + 1]
        headers = {"Content-Range": f"bytes {first}-{first + len(body) - 1}/{len(data)}"}
        return httpx.Response(206, content=body, headers=headers)

    http = httpx.Client(transport=httpx.MockTransport(handler), base_url="https://filings.xbrl.org")
    client = XbrlFilingsClient(http=http, cache=DiskCache())
    files = read_package_files(client, "/acme/report.zip")
    assert sorted(name.rsplit("/", 1)[1] for name in files) == ["acme-2024_lab-en.xml", "acme-2024_pre.xml"]
    assert files["acme/www.acme.example/acme-2024_pre.xml"] == PRESENTATION.encode()
    assert len(requested) < 5  # a few 64 KB blocks, not the 300 KB report
