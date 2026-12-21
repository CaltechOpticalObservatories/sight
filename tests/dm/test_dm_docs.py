"""Tests that the operations docs name the dm keywords the daemon registers."""
import re
from pathlib import Path
from typing import Final

from dm_keywords import KEYWORDS

OPERATIONS_DOCS: Final = Path(__file__).resolve().parents[2] / "docs" / "operations"
KEYWORD_PAGE: Final = OPERATIONS_DOCS / "dm_keywords.md"
# libby registers these for every daemon
LIBBY_KEYWORDS: Final = frozenset({"lasterror", "uptime"})
REGISTERED: Final = frozenset(KEYWORDS) | LIBBY_KEYWORDS


def _keyword_table_names(page: str) -> set[str]:
    """Return the names in the first column of every table headed `| Keyword |`."""
    names: set[str] = set()
    in_keyword_table = False
    for line in page.splitlines():
        if not line.startswith("|"):
            in_keyword_table = False
        elif line.startswith("| Keyword |"):
            in_keyword_table = True
        elif in_keyword_table and not line.startswith("|---"):
            first_cell = line.split("|")[1]
            names.update(re.findall(r"`([a-z]+)`", first_cell))
    return names


def test_keyword_page_lists_every_keyword() -> None:
    """The keyword reference page has a row for each keyword, and none the daemon lacks."""
    documented = _keyword_table_names(KEYWORD_PAGE.read_text(encoding="utf-8"))
    assert sorted(REGISTERED - documented) == [], "registered but not on dm_keywords.md"
    assert sorted(documented - REGISTERED) == [], "on dm_keywords.md but not registered"


def test_operations_pages_name_only_registered_keywords() -> None:
    """Every sg.dm.<keyword> written on an operations page is one the daemon registers."""
    unknown = {
        f"{page.name}: sg.dm.{name}"
        for page in sorted(OPERATIONS_DOCS.glob("*.md"))
        for name in re.findall(r"\bsg\.dm\.([a-z]+)", page.read_text(encoding="utf-8"))
        if name not in REGISTERED
    }
    assert sorted(unknown) == []
