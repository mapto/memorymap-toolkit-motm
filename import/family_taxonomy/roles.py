"""The result of the family augmentation and the role lookups built on it.

``augment_family_taxonomy`` returns a ``FamilyAugmentation``. It holds the
taxonomy with the legacy duplicates merged, and answers which node a source
label, a metadata relation label, or a belege role suffix stands for. Lookups
return a ``FamilyRole`` or None. An unknown label is never created here; the
caller decides whether to report it.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping

from family_taxonomy.keys import family_role_key
from family_taxonomy.model import FamilyRole
from taxonomy import Taxonomy


@dataclass(frozen=True)
class FamilyAugmentation:
    """The merged taxonomy and the lookups for the ``F – Familie`` branch.

    ``roles`` maps ``family_role_key(label)`` to the role of every kept node and
    every supplemental node. ``aliases`` maps a normalized source spelling to the
    canonical label, including the labels of merged legacy nodes.
    ``metadata_relations`` and ``role_suffixes`` map their normalized sources to
    canonical labels. Every target has been checked against ``roles``.
    """

    taxonomy: Taxonomy
    roles: Mapping[str, FamilyRole]
    aliases: Mapping[str, str]
    metadata_relations: Mapping[str, str]
    role_suffixes: Mapping[str, str]

    def _role_of(self, label: str | None) -> FamilyRole | None:
        return self.roles.get(family_role_key(label or "")) if label else None

    def resolve(self, label: str) -> FamilyRole | None:
        """Return the role for a source spelling, or None when it is unknown.

        Reviewed aliases are checked first, then the labels of the tree.
        """
        key = family_role_key(label)
        if not key:
            return None
        return self._role_of(self.aliases.get(key)) or self.roles.get(key)

    def resolve_relation(self, label: str) -> FamilyRole | None:
        """Return the role for a metadati family-table relation label, or None."""
        key = family_role_key(label)
        if not key:
            return None
        return self._role_of(self.metadata_relations.get(key)) or self.resolve(label)

    def resolve_suffix(self, suffix: str) -> FamilyRole | None:
        """Return the role for a belege ``mentioned_persons`` suffix, or None."""
        return self._role_of(
            self.role_suffixes.get(" ".join(suffix.split()).casefold())
        )
