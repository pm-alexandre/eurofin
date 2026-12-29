"""eurofin: European company financial statements from ESEF (XBRL) filings.

Example:
    >>> from eurofin import Company
    >>> Company("Vinci").financials().income_statement()  # doctest: +SKIP
"""

__version__ = "0.7.1"

from eurofin._growth import growth  # noqa: E402
from eurofin.belgian import BelgianCompany  # noqa: E402
from eurofin.charts import chart  # noqa: E402
from eurofin.checks import Issue  # noqa: E402
from eurofin.company import Company, Financials, compare  # noqa: E402
from eurofin.countries import countries  # noqa: E402
from eurofin.danish import DanishCompany  # noqa: E402
from eurofin.estonian import EstonianCompany  # noqa: E402
from eurofin.exceptions import (  # noqa: E402
    AmbiguousCompany,
    CompanyNotFound,
    EurofinError,
    NoFilingsFound,
    SourceUnavailable,
)
from eurofin.filing import Fact, Filing  # noqa: E402
from eurofin.find import find_company  # noqa: E402
from eurofin.finnish import FinnishCompany  # noqa: E402
from eurofin.french import FrenchCompany, open_company  # noqa: E402
from eurofin.latest import latest_filings  # noqa: E402
from eurofin.latvian import LatvianCompany  # noqa: E402
from eurofin.luxembourg import LuxembourgCompany  # noqa: E402
from eurofin.norwegian import NorwegianCompany  # noqa: E402
from eurofin.notes import Note, Notes  # noqa: E402
from eurofin.romanian import RomanianCompany  # noqa: E402
from eurofin.screener import screen, screen_metrics  # noqa: E402
from eurofin.slovak import SlovakCompany  # noqa: E402
from eurofin.statements import Statement  # noqa: E402
from eurofin.uk import UKCompany  # noqa: E402

__all__ = [
    "AmbiguousCompany",
    "Company",
    "CompanyNotFound",
    "countries",
    "DanishCompany",
    "FinnishCompany",
    "EstonianCompany",
    "UKCompany",
    "RomanianCompany",
    "NorwegianCompany",
    "BelgianCompany",
    "LuxembourgCompany",
    "EurofinError",
    "Fact",
    "Filing",
    "Financials",
    "FrenchCompany",
    "Issue",
    "LatvianCompany",
    "Note",
    "Notes",
    "SlovakCompany",
    "NoFilingsFound",
    "SourceUnavailable",
    "Statement",
    "__version__",
    "chart",
    "compare",
    "growth",
    "latest_filings",
    "open_company",
    "find_company",
    "screen",
    "screen_metrics",
]
