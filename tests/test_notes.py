"""Annual report text: notes, entity details and links (fixtures: trimmed real ESEF reports)."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from eurofin import Company, Filing
from eurofin.notes import Note, Notes, entity_info_from_report, html_to_text, note_title, notes_from_report

FIXTURES = Path(__file__).parent / "fixtures" / "notes"


def load(stem: str) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((FIXTURES / f"{stem}.json").read_text(encoding="utf-8"))
    return data


def filing_for(stem: str, monkeypatch: pytest.MonkeyPatch) -> Filing:
    data = load(stem)
    meta = data["meta"]
    filing = Filing(
        id=meta["id"],
        lei=meta["lei"],
        period_end=date.fromisoformat(meta["period_end"]),
        json_url="/offline.json",
        viewer_url=meta["viewer_url"],
        package_url="/x/report.zip",
    )
    monkeypatch.setattr(Filing, "report", lambda self: data)
    return filing


def test_html_to_text_handles_blocks_cells_and_css_lines() -> None:
    assert html_to_text("<div>Income tax</div><table><tr><td>2025</td><td>(2 661)</td></tr></table>") == (
        "Income tax\n2025 | (2 661)"
    )
    # PDF-converted reports place each line with CSS: lines must not be glued together.
    placed = (
        '<span style="clear:left">2.6 Income taxes</span>'
        '<span style="position: absolute; top: 0px">'
        "<span>DKK million</span><span> </span><span>2025</span></span>"
        '<span style="position: absolute; top: 9px"><span>Current tax</span><span>30,239</span></span>'
    )
    assert html_to_text(placed) == "2.6 Income taxes\nDKK million 2025\nCurrent tax30,239"
    assert html_to_text("b&eacute;n&#xe9;ﬁces<style>p{}</style><br/>x") == "bénéfices\nx"
    assert html_to_text("  plain\xa0text  ") == "plain text"


def test_note_titles() -> None:
    assert note_title("ifrs-full:DisclosureOfIncomeTaxExplanatory") == "Income tax"
    assert note_title("ifrs-full:DisclosureOfEntitysReportableSegmentsExplanatory") == (
        "Entity's reportable segments"
    )
    assert note_title("VINCI:DisclosureOfClimateRisk") == "Climate risk"


def test_notes_of_a_report_whose_lines_are_placed_with_css() -> None:
    notes = notes_from_report(load("novo"), company="Novo Nordisk A/S", fiscal_year=2025)
    assert [n.title for n in notes] == [
        "Statement of IFRS compliance",
        "Income tax",
        "Accounting policy for income tax",
        "Goodwill",
    ]
    tax = notes["income tax"]
    assert tax.concept == "ifrs-full:DisclosureOfIncomeTaxExplanatory" and tax.language == "en"
    lines = tax.text.splitlines()
    assert lines[0] == "2.6 Income taxes and deferred income taxes"
    # Checked against Novo Nordisk's Annual Report 2025, note 2.6 (DKK million).
    assert "Current tax on profit for the year 30,239 32,082 25,918" in lines
    assert "Income taxes in the income statement 28,106 26,203 20,991" in lines
    assert "Income tax" in str(tax) and "30,239" in str(tax)
    assert not tax.is_extension and not tax.is_policy and notes[2].is_policy


def test_search_and_lookup(monkeypatch: pytest.MonkeyPatch) -> None:
    notes = filing_for("asml", monkeypatch).notes()
    assert notes.company == "ASML Holding N.V." and notes.fiscal_year == 2025
    assert [n.title for n in notes.search("income tax")] == ["Accounting policy for income tax"]
    assert notes["ifrs-full:DisclosureOfGoodwillExplanatory"].title == "Goodwill"
    assert notes["DisclosureOfGoodwillExplanatory"] is notes["goodwill"] is notes[2]
    assert [n.title for n in notes.search("Cymer", in_text=True)] == ["Goodwill"]
    assert len(notes.search("")) == len(notes)
    with pytest.raises(KeyError, match="No note matches 'leases'"):
        notes["leases"]
    frame = notes.to_df()
    assert frame.columns.tolist() == ["title", "concept", "language", "characters"]
    assert frame["characters"].gt(0).all()
    assert "Goodwill" in repr(notes) and "<table" in notes._repr_html_()
    assert "Goodwill" in Note("c:X", "Goodwill", "<p>a</p>")._repr_html_()


def test_entity_info(monkeypatch: pytest.MonkeyPatch) -> None:
    info = entity_info_from_report(load("novo"))
    assert info == {
        "name": "Novo Nordisk A/S",
        "legal_form": "A/S",
        "registered_office": "Novo Alle 1, 2880 Bagsværd, Denmark",
        "domicile": "Denmark",
        "country_of_incorporation": "Denmark",
        "principal_place_of_business": "Denmark",
        "activities": info["activities"],
        "parent": "Novo Holdings A/S",
        "ultimate_parent": "Novo Nordisk Foundation",
    }
    asml = filing_for("asml", monkeypatch)
    assert asml.entity_info()["legal_form"] == "N.V."  # the final stop of an abbreviation stays
    assert asml.package_link == "https://filings.xbrl.org/x/report.zip"


def test_open_uses_the_viewer(monkeypatch: pytest.MonkeyPatch) -> None:
    opened: list[str] = []
    monkeypatch.setattr("webbrowser.open", opened.append)
    filing = filing_for("asml", monkeypatch)
    assert filing.open() == filing.viewer_url and opened == [filing.viewer_url]


class _Listed:
    """Stands for a listed Company whose latest annual report is the ASML fixture."""

    name = "ASML Holding N.V."
    lei = "724500Y6DUVHQD6OXN27"

    def __init__(self, filing: Filing) -> None:
        self.filing = filing

    def annual_report(self, year: int | None = None) -> Filing:
        return self.filing

    def notes(self, year: int | None = None) -> Notes:
        return self.filing.notes()

    def info(self) -> dict[str, str]:
        return Company.info(self)  # type: ignore[arg-type]

    def filings(self) -> list[Filing]:
        return [self.filing]


def test_company_info_adds_identity_and_link(monkeypatch: pytest.MonkeyPatch) -> None:
    listed = _Listed(filing_for("asml", monkeypatch))
    info = listed.info()
    assert info["lei"] == "724500Y6DUVHQD6OXN27" and info["registered_office"].startswith("De Run 6501")
    assert info["report"].endswith("ixbrlviewer.html")


def test_cli_and_mcp(monkeypatch: pytest.MonkeyPatch) -> None:
    from typer.testing import CliRunner

    import eurofin.cli
    import eurofin.mcp_server
    from eurofin.cli import app

    from .test_mcp_server import call

    listed = _Listed(filing_for("asml", monkeypatch))
    monkeypatch.setattr(eurofin.cli, "_listed", lambda company, country: listed)
    monkeypatch.setattr(eurofin.mcp_server, "_listed", lambda company: listed)
    monkeypatch.setattr("webbrowser.open", lambda url: True)
    env = {"COLUMNS": "200"}
    runner = CliRunner()
    listing = runner.invoke(app, ["notes", "asml"], env=env)
    assert listing.exit_code == 0, listing.output
    assert "Goodwill" in listing.output and "ifrs-full:StatementOfIFRSCompliance" in listing.output
    one = runner.invoke(app, ["notes", "asml", "goodwill"], env=env)
    assert one.exit_code == 0 and "CGU Cymer Light Sources" in one.output
    found = runner.invoke(app, ["notes", "asml", "Cymer", "--in-text"], env=env)
    assert "Goodwill" in found.output and "Accounting policy" not in found.output
    missing = runner.invoke(app, ["notes", "asml", "leases"], env=env)
    assert missing.exit_code == 1 and "--in-text" in missing.output
    assert "Veldhoven" in runner.invoke(app, ["info", "asml"], env=env).output
    assert "2025-12-31" in runner.invoke(app, ["filings", "asml"], env=env).output
    assert "ixbrlviewer" in runner.invoke(app, ["open", "asml"], env=env).output

    error, listed_notes = call("get_report_notes", {"company": "asml"})
    assert not error and listed_notes["fiscal_year"] == 2025 and len(listed_notes["notes"]) == 4
    error, goodwill = call("get_report_notes", {"company": "asml", "topic": "goodwill", "max_chars": 50})
    assert not error and goodwill["title"] == "Goodwill" and goodwill["truncated"]
    assert len(goodwill["text"]) == 50 and goodwill["language"] == "en"
    error, info = call("get_company_info", {"company": "asml"})
    assert not error and info["legal_form"] == "N.V."
    error, message = call("get_report_notes", {"company": "asml", "topic": "leases"})
    assert error and "search_text" in str(message)


def test_national_companies_have_no_report_text(monkeypatch: pytest.MonkeyPatch) -> None:
    from typer.testing import CliRunner

    import eurofin.cli
    from eurofin.cli import app

    class Registry:
        name = "SOME COMPANY"

    monkeypatch.setattr(eurofin.cli, "open_company", lambda *a, **k: Registry())
    result = CliRunner().invoke(app, ["notes", "552081317"], env={"COLUMNS": "200"})
    assert result.exit_code == 1 and "only listed companies publish" in result.output
