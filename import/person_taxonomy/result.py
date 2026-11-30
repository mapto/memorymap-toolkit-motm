"""The result of the Personae merge and the alias table built from it.

``augment`` merges the people into the taxonomy and calls these functions once at
the end: ``_personae_leaf_labels`` finds the final person leaves, and
``_normalized_aliases`` points every reviewed or discovered spelling at one of
them. ``PersonaeAugmentation`` holds the two results.
"""

from dataclasses import dataclass
from typing import Mapping, Sequence

from person_taxonomy.hierarchy import _is_collective_label, _is_personae_occurrence
from person_taxonomy.keys import person_taxonomy_key
from person_taxonomy.model import PersonTaxonomyError
from taxonomy import Taxonomy, TaxonomyOccurrence


@dataclass(frozen=True)
class PersonaeAugmentation:
    """The Personae taxonomy with person leaves, and the aliases it resolves."""

    taxonomy: Taxonomy
    aliases: Mapping[str, str]


def _personae_leaf_labels(
    occurrences: Sequence[TaxonomyOccurrence], personae_root_index: int
) -> dict[str, str]:
    """Map each person key to its Personae leaf label, rejecting ambiguous keys."""
    merged_parent_indexes = {
        occurrence.parent_index
        for occurrence in occurrences
        if occurrence.parent_index is not None
    }
    leaf_labels: dict[str, str] = {}
    for index, occurrence in enumerate(occurrences):
        if (
            not _is_personae_occurrence(occurrence)
            or index == personae_root_index
            or index in merged_parent_indexes
            or _is_collective_label(occurrence.label)
        ):
            continue
        key = person_taxonomy_key(occurrence.label)
        previous = leaf_labels.get(key)
        if previous and previous != occurrence.label:
            raise PersonTaxonomyError(
                f"Personae aliases are ambiguous between {previous!r} and {occurrence.label!r}"
            )
        leaf_labels[key] = occurrence.label
    return leaf_labels


def _normalized_aliases(
    aliases: Mapping[str, str],
    referenced_alias_keys: set[str],
    leaf_labels: Mapping[str, str],
) -> dict[str, str]:
    """Point each alias at its leaf label; drop unreferenced dangling aliases."""
    normalized_aliases: dict[str, str] = {}
    for source_key, target in aliases.items():
        target_label = leaf_labels.get(person_taxonomy_key(target))
        if target_label is None:
            if source_key not in referenced_alias_keys:
                continue
            raise PersonTaxonomyError(
                f"Person alias target {target!r} does not identify a Personae person leaf"
            )
        normalized_aliases[source_key] = target_label

    for label in leaf_labels.values():
        normalized_aliases.setdefault(person_taxonomy_key(label), label)
    return normalized_aliases
