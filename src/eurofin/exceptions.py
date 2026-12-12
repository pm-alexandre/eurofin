"""Exceptions raised by eurofin."""

from __future__ import annotations


class EurofinError(Exception):
    """Base class for every error raised by eurofin."""


class CompanyNotFound(EurofinError):
    """No company matches the query.

    Attributes:
        query: What the user searched for.
        suggestions: Names of close matches, possibly empty.
    """

    def __init__(self, query: str, suggestions: list[str] | None = None) -> None:
        self.query = query
        self.suggestions = suggestions or []
        msg = f"No company found for {query!r} on filings.xbrl.org."
        if self.suggestions:
            msg += " Did you mean: " + ", ".join(self.suggestions) + "?"
        else:
            msg += " Try a shorter part of the name, or the company's LEI."
        super().__init__(msg)


class AmbiguousCompany(EurofinError):
    """Several companies match the query.

    Attributes:
        query: What the user searched for.
        matches: ``(lei, name)`` pairs of the matching companies.
    """

    def __init__(self, query: str, matches: list[tuple[str, str]]) -> None:
        self.query = query
        self.matches = matches
        listing = "\n".join(f"  - {name} (LEI {lei})" for lei, name in matches)
        super().__init__(
            f"{len(matches)} companies match {query!r}. Use a more precise name or pass the LEI:\n{listing}"
        )


class NoFilingsFound(EurofinError):
    """The company exists but has no usable filing for the request."""
