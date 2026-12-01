"""Hierarchy helpers for the Personae branch.

``augment_personae_taxonomy`` edits the Personae branch as a list of
``TaxonomyOccurrence`` records. The shared list helpers live in
``taxonomy.occurrences``. The helpers here rebuild the ``hierarchy`` dictionary
for the merged ``Taxonomy``, identify Personae nodes, and flag collective family
nodes, which name a family rather than a person.

The helpers are internal to the package. They do not call the API or touch the
filesystem.
"""

from __future__ import annotations

from typing import Sequence

from person_taxonomy.keys import person_taxonomy_key
from taxonomy import Hierarchy, TaxonomyOccurrence, _extract_key, _label_key


def _hierarchy_from_occurrences(occurrences: Sequence[TaxonomyOccurrence]) -> Hierarchy:
    """Rebuild the label-keyed hierarchy that ``Taxonomy`` expects.

    The result maps ``ROOT_KEY`` to the top-level labels and every label to its
    child labels, with an empty tuple for a leaf. It is recomputed after
    augmentation edits the occurrences, so the merged taxonomy's ``hierarchy``
    agrees with its occurrences. Repeated labels share one entry, so uniqueness
    is checked separately by ``Taxonomy.validate_unique_labels``.
    """
    return Hierarchy.from_occurrences(occurrences)


def _is_personae_occurrence(occurrence: TaxonomyOccurrence) -> bool:
    return _label_key(_extract_key(occurrence.top_level)) == _label_key("Personae")


def _is_collective_label(label: str) -> bool:
    return person_taxonomy_key(label).endswith((" familie", " family"))
