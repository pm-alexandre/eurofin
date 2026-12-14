"""Company lookup by stock ticker (Wikidata + filings.xbrl.org, recorded)."""

from __future__ import annotations

import pytest

from eurofin import AmbiguousCompany, Company, CompanyNotFound
from eurofin.sources.tickers import Listing, on_exchange, split_ticker


def test_split_ticker() -> None:
    assert split_ticker("dg.pa") == ("DG", "PA")
    assert split_ticker("ASML") == ("ASML", None)
    assert split_ticker("Air Liquide") is None
    assert split_ticker("213800WFQ334R8UXUG83") is None  # an LEI is too long for a ticker


def test_exchange_suffixes() -> None:
    paris = Listing("Vinci", "DG", "Euronext Paris", "213800WFQ334R8UXUG83")
    nyse = Listing("Dollar General", "DG", "New York Stock Exchange", "OPX52SQVOZI8IVSWYU66")
    assert on_exchange(paris, "PA") and not on_exchange(nyse, "PA")
    assert on_exchange(nyse, None) and nyse.in_us and not paris.in_us


@pytest.mark.vcr
def test_ticker_with_exchange_suffix() -> None:
    assert Company("MC.PA").lei == "IOG4E947OATN0KJYSD45"  # LVMH, not Moelis (NYSE)


@pytest.mark.vcr
def test_ticker_in_capitals_comes_before_names() -> None:
    assert Company("DG").name == "VINCI"  # Dollar General (NYSE) publishes no ESEF report


@pytest.mark.vcr
def test_lowercase_ticker_is_offered_first_among_name_matches() -> None:
    with pytest.raises(AmbiguousCompany) as info:
        Company("dg")
    assert info.value.matches[0] == ("213800WFQ334R8UXUG83", "VINCI (ticker DG)")


@pytest.mark.vcr
def test_us_company_points_to_edgartools() -> None:
    with pytest.raises(CompanyNotFound, match="Nvidia.*EdgarTools"):
        Company("nvda")


@pytest.mark.vcr
def test_usual_name_when_the_registered_one_differs() -> None:
    # filings.xbrl.org only knows "INDUSTRIA DE DISEÑO TEXTIL, S.A."; Wikidata knows "Inditex".
    inditex = Company("Inditex")
    assert (inditex.lei, inditex.name) == ("549300TTCXZOGZM2EY83", "INDUSTRIA DE DISEÑO TEXTIL, S.A.")


@pytest.mark.vcr
def test_unknown_name_still_raises() -> None:
    with pytest.raises(CompanyNotFound):
        Company("Zzqx Nonexistent Holdings")
