"""From a company name to the registry number: ``"LV:lidl"``, or a bare name found nowhere listed.

A name is never guessed: it opens a company only when one company clearly bears it. Otherwise the
error lists the matches with the id to pass (``LV:40203023760``).
"""

from __future__ import annotations

import logging
import re

from eurofin.countries import ALIASES, country
from eurofin.danish import SUPPORTED_COUNTRIES, _normalise
from eurofin.exceptions import AmbiguousCompany, CompanyNotFound, EurofinError
from eurofin.find import (
    FIND_SOURCES,
    Row,
    _default_sources,
    _fold,
    _matches,
    is_active,
    search_source,
    search_sources,
)

logger = logging.getLogger(__name__)

_PREFIX = re.compile(r"^\s*([A-Za-z]{2})\s*:\s*(\S.*)$")
_SEARCH_LIMIT = 20
_PER_REGISTRY = 3  # matches of each registry listed for a name typed without a country
# Legal forms around registered names, folded, longest first: "SIA Lidl", "Lidl Slovenská republika, s.r.o.".
_FORMS = (
    ("sabiedriba ar ierobezotu atbildibu", "akciju sabiedriba", "osauhing", "aktsiaselts")
    + ("aktieselskab", "aktieselskapet", "anpartsselskab", "osakeyhtio", "societe anonyme")
    + ("naamloze vennootschap", "besloten vennootschap", "spol s r o", "s r o", "sro", "a s", "v o s")
    + ("k s", "sia", "asa", "as", "ou", "uab", "ab", "oyj", "oy", "ky", "aps", "sasu", "sas", "sarl")
    + ("srl", "scs", "sca", "sa", "se", "bv", "nv", "ltd", "limited", "plc", "llp", "spa", "gmbh")
)


def bare_name(name: str) -> str:
    """A registered name without case, accents, punctuation and legal form.

    Example:
        >>> bare_name('SIA "Lidl Latvija"'), bare_name("SLOVNAFT, a.s."), bare_name("Selver AS")
        ('lidl latvija', 'slovnaft', 'selver')
    """
    text = " ".join(re.sub(r"[^0-9a-z&]+", " ", _fold(name)).split())
    changed = True
    while changed:
        changed = False
        for form in _FORMS:
            for shorter in (text.removeprefix(f"{form} "), text.removesuffix(f" {form}")):
                if shorter != text:
                    text, changed = shorter, True
                    break
    return text


def is_name(code: str, text: str) -> bool:
    """Whether what follows a country prefix is a name rather than a (maybe mistyped) number.

    Example:
        >>> is_name("LV", "lidl"), is_name("LV", "40203023760"), is_name("LV", "4020302376")
        (True, False, False)
    """
    if code in SUPPORTED_COUNTRIES:
        try:
            _normalise(code, text)
        except ValueError:
            pass
        else:
            return False
    letters, digits = sum(c.isalpha() for c in text), sum(c.isdigit() for c in text)
    return letters > 2 or digits < 3


def split_named(query: str) -> tuple[str, str] | None:
    """``("LV", "lidl")`` for ``"LV:lidl"``; ``None`` for a number, or without a country prefix.

    Example:
        >>> split_named("uk: tesco"), split_named("DK:54562519"), split_named("Vinci")
        (('GB', 'tesco'), None, None)
    """
    match = _PREFIX.match(query)
    if match is None:
        return None
    code = ALIASES.get(match.group(1).upper(), match.group(1).upper())
    if country(code) is None or not is_name(code, match.group(2)):
        return None
    return code, match.group(2).strip()


def national_id(code: str, name: str) -> str:
    """The id (``"LV:40203023760"``) of the one company called ``name`` in a national registry.

    Raises:
        CompanyNotFound: No company of the registry has this name.
        AmbiguousCompany: Several do; the message lists them with their id.
        EurofinError: The registry has no name search.

    Example:
        >>> national_id("LV", "lidl latvija")  # doctest: +SKIP
        'LV:40203023760'
    """
    place = country(code)
    assert place is not None
    if code not in FIND_SOURCES:
        raise EurofinError(
            f"{place.name}'s registry has no name search: give the number, e.g. {place.example}. "
            f"For a listed company, use its name with --country {code} "
            f'(country="{code}" in Python).'
        )
    rows = [r for r in search_source(code, name, _SEARCH_LIMIT) if _matches(name, r["company"])]
    rows = [r for r in rows if is_active(r)] or rows
    rows = [r for r in rows if _matches(name, r["company"], whole_words=True)] or rows
    if not rows:
        raise CompanyNotFound(name, source=str(place.registry), identifier="registry number")
    exact = [r for r in rows if bare_name(r["company"]) == bare_name(name)]
    chosen = exact if len(exact) == 1 else rows
    if len(chosen) > 1:
        raise AmbiguousCompany(name, _pairs(exact + [r for r in rows if r not in exact]), identifier="id")
    if len(rows) > 1:
        logger.warning(
            '%r read as %s (%s). Other companies have this word in their name: eurofin find "%s" --in %s',
            name,
            chosen[0]["company"],
            chosen[0]["id"],
            name,
            code,
        )
    return chosen[0]["id"]


def registry_matches(name: str, only: str | None = None) -> tuple[list[Row], bool]:
    """Companies called ``name`` in the national registries, closest names first.

    Args:
        name: Company name, or part of it.
        only: Code of the one country to search, instead of all of them.

    Returns:
        The matches, and whether every registry covered could be searched (so that a single
        match is the only one).
    """
    if only is None:
        sources = [s for s in _default_sources() if s != "listed"]
    else:
        sources = [only] if only in FIND_SOURCES else []
    results, errors = search_sources(name, sources, _PER_REGISTRY if only is None else _SEARCH_LIMIT)
    ranked = [
        (bare_name(row["company"]) != bare_name(name), rank, row)
        for source in sources
        for rank, row in enumerate(results.get(source, []))
        if _matches(name, row["company"]) and is_active(row)
    ]
    ranked = [e for e in ranked if _matches(name, e[2]["company"], whole_words=True)] or ranked
    ranked.sort(key=lambda entry: entry[:2])
    return [row for _, _, row in ranked], not errors


def _pairs(rows: list[Row]) -> list[tuple[str, str]]:
    return [(r["id"], r["company"]) for r in rows]


def find_unlisted(name: str) -> str | None:
    """The id of the only company called ``name`` in the registries, ``None`` when there is none.

    Raises:
        AmbiguousCompany: Several companies match, whatever their country.
    """
    rows, complete = registry_matches(name)
    if not rows:
        return None
    if len(rows) > 1 or not complete:
        raise AmbiguousCompany(name, _pairs(rows), identifier="id")
    logger.warning("%r is not a listed company: read as %s (%s).", name, rows[0]["company"], rows[0]["id"])
    return rows[0]["id"]
