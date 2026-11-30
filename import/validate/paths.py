"""Folders and files that the validation reads.

The checks read these as ``paths.SOURCE_DIR`` and so on, instead of importing the
names, so a test can point one folder somewhere else with ``monkeypatch.setattr``
and every check sees the change.
"""

from __future__ import annotations

from pathlib import Path

from locations import LOCATIONS_WORKBOOK_PATH

IMPORT_DIR = Path(__file__).resolve().parent.parent
REPO_ROOT = IMPORT_DIR.parent
DATA_DIR = REPO_ROOT / "data"
SOURCE_DIR = DATA_DIR / "nuove schede"
TEMPLATE_DIR = DATA_DIR / "template"
MAXQDA_DIR = DATA_DIR / "maxqda"
MAXQDA_TAXONOMY = MAXQDA_DIR / "MAXQDA_Code_System.mmd"
DOCS_TAXONOMY = REPO_ROOT / "docs" / "mqda_coding_taxonomy.mmd"
LOCATION_WORKBOOK = LOCATIONS_WORKBOOK_PATH


def display(path: Path) -> str:
    """Return ``path`` relative to the repository, or unchanged when it lies outside."""
    try:
        return str(path.relative_to(REPO_ROOT))
    except ValueError:
        return str(path)
