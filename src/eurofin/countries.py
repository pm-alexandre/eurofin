"""Countries covered by eurofin, their ISO codes and how to name a company of each.

Country codes are ISO 3166-1 alpha-2 (``FR``, ``DK``...), as on filings.xbrl.org. The EU's own
abbreviations for the United Kingdom and Greece (``UK``, ``EL``) are accepted too.

Example:
    >>> from eurofin import countries
    >>> countries().loc["LU", "registry_example"]
    'LU:B10807'
"""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

ALIASES = {"UK": "GB", "EL": "GR"}


@dataclass(frozen=True)
class Country:
    """One country: whether its listed groups and its other companies are covered.

    Attributes:
        code: ISO 3166-1 alpha-2 code, used with ``country=`` / ``--country`` and as prefix.
        name: English name.
        listed: True when its listed groups' ESEF annual reports are on filings.xbrl.org.
        registry: The national source of every company's accounts, or None.
        number: How to write a company's registry number for eurofin.
        example: A registry number that works, or None.
        note: Why the country's other companies are not covered, or a limit worth knowing.
    """

    code: str
    name: str
    listed: bool
    registry: str | None = None
    number: str | None = None
    example: str | None = None
    note: str = ""


# Listed: countries with ESEF reports on filings.xbrl.org (checked December 2026).
# Registries: the sources eurofin reads; docs/registries.md explains the countries left out.
COUNTRIES: tuple[Country, ...] = (
    Country("FR", "France", True, "INPI (free account needed)", "SIREN, 9 digits, no prefix", "552081317"),
    Country(
        "GB",
        "United Kingdom",
        True,
        "Companies House (free API key needed)",
        "GB: + company number",
        "GB:02897158",
    ),
    Country("DK", "Denmark", True, "Danish Business Authority (CVR)", "DK: + CVR, 8 digits", "DK:54562519"),
    Country(
        "NO",
        "Norway",
        True,
        "Brønnøysund Register of Company Accounts",
        "NO: + organisation number, 9 digits",
        "NO:923609016",
        "last 3 years filed",
    ),
    Country(
        "BE",
        "Belgium",
        True,
        "National Bank of Belgium (Central Balance Sheet Office)",
        "BE: + enterprise number, 10 digits",
        "BE:0403170701",
        "accounts filed from 2022",
    ),
    Country(
        "LU",
        "Luxembourg",
        True,
        "STATEC – Centrale des bilans (open data)",
        "LU: + RCS number, a letter and digits",
        "LU:B10807",
        "yearly files of about 250 MB, downloaded once",
    ),
    Country(
        "FI",
        "Finland",
        True,
        "Finnish Patent and Registration Office (PRH)",
        "FI: + Business ID",
        "FI:0681365-1",
    ),
    Country(
        "EE",
        "Estonia",
        True,
        "e-Business Register (open data)",
        "EE: + registry code, 8 digits",
        "EE:10238429",
    ),
    Country(
        "LV",
        "Latvia",
        True,
        "Register of Enterprises (open data)",
        "LV: + registration number, 11 digits",
        "LV:40003032949",
    ),
    Country(
        "SK", "Slovakia", True, "Register of Financial Statements (RÚZ)", "SK: + IČO, 8 digits", "SK:00681300"
    ),
    Country(
        "RO",
        "Romania",
        True,
        "ANAF (tax administration)",
        "RO: + fiscal code (CUI)",
        "RO:160796",
        "key figures only",
    ),
    Country("AT", "Austria", True, note="registry data needs an Austrian eID"),
    Country("BG", "Bulgaria", False, note="no open accounts data"),
    Country("HR", "Croatia", True, note="registry needs a login, no commercial reuse"),
    Country("CY", "Cyprus", True, note="no open accounts data"),
    Country("CZ", "Czechia", True, note="accounts filed as PDF only"),
    Country("DE", "Germany", False, note="no open accounts data"),
    Country("GR", "Greece", True, note="accounts filed as PDF only"),
    Country("HU", "Hungary", True, note="registry behind a CAPTCHA"),
    Country("IE", "Ireland", False, note="no open accounts data"),
    Country("IS", "Iceland", True, note="no open accounts data"),
    Country("IT", "Italy", True, note="accounts sold per document"),
    Country("LI", "Liechtenstein", False, note="no open accounts data"),
    Country("LT", "Lithuania", True, note="open data has only 3 figures per company"),
    Country("MT", "Malta", True, note="no open accounts data"),
    Country("NL", "Netherlands", True, note="registry open data limits requests too much for now"),
    Country("PL", "Poland", True, note="registry behind bot protection"),
    Country("PT", "Portugal", True, note="accounts sold per document"),
    Country("SE", "Sweden", True, note="in preparation (Bolagsverket, free key)"),
    Country("SI", "Slovenia", True, note="bulk data is paid"),
    Country("ES", "Spain", True, note="accounts sold per document"),
)
_BY_CODE = {c.code: c for c in COUNTRIES}


def normalise_country(code: str) -> str:
    """Upper-case ISO 3166-1 alpha-2 code, with ``UK`` and ``EL`` read as ``GB`` and ``GR``.

    Raises:
        ValueError: The code is not two letters.

    Example:
        >>> normalise_country("uk"), normalise_country(" fr ")
        ('GB', 'FR')
    """
    clean = code.strip().upper()
    if len(clean) != 2 or not clean.isalpha():
        raise ValueError(
            f"{code!r} is not a country code: use two letters (ISO 3166-1 alpha-2), such as FR or DE. "
            "`eurofin countries` lists them."
        )
    return ALIASES.get(clean, clean)


def country(code: str) -> Country | None:
    """The country of a code or English name, or None when eurofin has nothing for it.

    Example:
        >>> country("uk").name, country("Luxembourg").code
        ('United Kingdom', 'LU')
    """
    by_name = {c.name.casefold(): c for c in COUNTRIES}
    if code.strip().casefold() in by_name:
        return by_name[code.strip().casefold()]
    return _BY_CODE.get(normalise_country(code))


def countries() -> pd.DataFrame:
    """Every country eurofin knows, indexed by ISO code: listed groups, registry, number format.

    Countries whose unlisted companies are covered come first.

    Example:
        >>> table = countries()
        >>> table.loc["DK", ["listed", "registry_number"]].tolist()
        [True, 'DK: + CVR, 8 digits']
    """
    rows = [
        {
            "code": c.code,
            "country": c.name,
            "listed": c.listed,
            "registry": c.registry,
            "registry_number": c.number,
            "registry_example": c.example,
            "note": c.note,
        }
        for c in COUNTRIES
    ]
    return pd.DataFrame(rows).set_index("code")
