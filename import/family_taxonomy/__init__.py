"""Canonical family roles for the ``F – Familie`` branch.

Belege, metadati, and chronotopi name family roles in different spellings. This
package owns the one canonical kinship tree and maps every reviewed spelling to
exactly one node of it. It makes no API calls and writes no files. The concept
writes happen in ``taxonomy_import``, which receives the result.

The entry point is ``augment_family_taxonomy``, which the chronotopi notebook
calls before the taxonomy import, next to ``augment_personae_taxonomy``::

    from family_taxonomy import augment_family_taxonomy

    family = augment_family_taxonomy(taxonomy)
    taxonomy = family.taxonomy
    role = family.resolve("S  Schwester")   # FamilyRole for "S – Schwester"

The submodules are ``keys`` (normalization), ``model`` (error and value types),
``synonyms`` (loading ``data/family_taxonomy_synonyms.json``), ``roles`` (the
result and its lookups), ``augment`` (the merge), ``importing`` (concept IDs of
roles and label resolvers for ``taxonomy_import``), and ``relatives`` (the role
of each relative named in a metadati workbook, for the chronotopi events).
"""

from family_taxonomy.augment import augment_family_taxonomy
from family_taxonomy.keys import family_role_code, family_role_key
from family_taxonomy.model import (
    FamilyRole,
    FamilyTaxonomyError,
    FamilyTaxonomySynonyms,
)
from family_taxonomy.roles import FamilyAugmentation
from family_taxonomy.synonyms import (
    FAMILY_TAXONOMY_SYNONYMS_PATH,
    load_family_taxonomy_synonyms,
)

__all__ = [
    "FAMILY_TAXONOMY_SYNONYMS_PATH",
    "FamilyAugmentation",
    "FamilyRole",
    "FamilyTaxonomyError",
    "FamilyTaxonomySynonyms",
    "augment_family_taxonomy",
    "family_role_code",
    "family_role_key",
    "load_family_taxonomy_synonyms",
]
