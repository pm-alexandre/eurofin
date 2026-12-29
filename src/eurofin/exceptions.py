"""Exceptions raised by eurofin."""

from __future__ import annotations

_MAX_LISTED = 10  # companies listed in an AmbiguousCompany message


class EurofinError(Exception):
    """Base class for every error raised by eurofin."""


class CompanyNotFound(EurofinError):
    """No company matches the query.

    Attributes:
        query: What the user searched for.
        suggestions: Names of close matches, possibly empty.
        hint: What eurofin knows about the query (e.g. the ticker of a US company), or ``None``.
    """

    def __init__(
        self,
        query: str,
        suggestions: list[str] | None = None,
        *,
        source: str = "filings.xbrl.org",
        identifier: str = "LEI",
        hint: str | None = None,
    ) -> None:
        self.query = query
        self.suggestions = suggestions or []
        self.hint = hint
        msg = f"No company found for {query!r} on {source}."
        if hint:
            msg += f" {hint}"
        elif self.suggestions:
            msg += " Did you mean: " + ", ".join(self.suggestions) + "?"
        elif identifier == "LEI":
            msg += (
                " Try a shorter part of the name, the LEI or the ticker (e.g. MC.PA). eurofin covers "
                "companies listed in the EU, French companies (SIREN, INPI source), Danish "
                "companies (DK:<CVR number>), Finnish companies (FI:<Business ID>), Slovak "
                "companies (SK:<IČO>) and Latvian companies (LV:<registration number>)."
            )
        else:
            msg += f" Try a shorter part of the name, or the company's {identifier}."
        super().__init__(msg)


class AmbiguousCompany(EurofinError):
    """Several companies match the query.

    Attributes:
        query: What the user searched for.
        matches: ``(identifier, name)`` pairs of the matching companies (LEI, or SIREN for
            French companies).
    """

    def __init__(self, query: str, matches: list[tuple[str, str]], *, identifier: str = "LEI") -> None:
        self.query = query
        self.matches = matches
        shown = matches[:_MAX_LISTED]
        listing = "\n".join(f"  - {name} ({identifier} {key})" for key, name in shown)
        if len(matches) > len(shown):
            listing += f"\n  ... and {len(matches) - len(shown)} more"
        super().__init__(
            f"{len(matches)} {'company matches' if len(matches) == 1 else 'companies match'} {query!r}. "
            f"Use a more precise name or pass the {identifier}:\n{listing}"
        )


class SourceUnavailable(EurofinError):
    """The service that holds the reports does not answer, and no saved copy can replace it."""


class NoFilingsFound(EurofinError):
    """The company exists but has no usable filing for the request."""
