"""Error and value types for the family taxonomy.

``FamilyTaxonomyError`` signals that a source role cannot be mapped to one node
of the ``F – Familie`` branch. ``FamilyTaxonomySynonyms`` is the loaded,
read-only view of ``data/family_taxonomy_synonyms.json``. ``FamilyRole`` names
one node of the canonical tree, either an existing MAXQDA node or a
supplemental one that the import creates on demand.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping


class FamilyTaxonomyError(ValueError):
    """Raised when source family labels cannot be mapped unambiguously."""


@dataclass(frozen=True)
class FamilyRole:
    """One node of the canonical family tree.

    ``label`` is the concept label and ``code`` its MAXQDA prefix, such as ``GE``,
    or None. ``parent_label`` is None for the branch root. ``path`` runs from the
    root to the node. ``supplemental`` is True for a node that is not in the
    MAXQDA export and is created under ``parent_label`` when a source needs it.
    """

    label: str
    code: str | None
    parent_label: str | None
    path: tuple[str, ...]
    supplemental: bool = False


@dataclass(frozen=True)
class FamilyTaxonomySynonyms:
    """The reviewed family synonym table.

    ``aliases`` maps a normalized source spelling to a canonical label.
    ``metadata_relations`` does the same for relation labels of the metadati
    family table. ``role_suffixes`` maps a belege ``mentioned_persons`` suffix,
    such as ``father``, to a canonical label. ``canonical_parents`` maps the
    label of each supplemental node to the label of its parent.
    """

    aliases: Mapping[str, str]
    metadata_relations: Mapping[str, str]
    role_suffixes: Mapping[str, str]
    canonical_parents: Mapping[str, str]
