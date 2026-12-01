"""Building the canonical family tree on top of the MAXQDA export.

The ``F – Familie`` branch of the MAXQDA code system holds two overlapping
vocabularies: abbreviated codes such as ``S – Schwester`` and a legacy block of
plain names such as ``Schwester``. ``augment_family_taxonomy`` merges them into
one tree and returns a ``FamilyAugmentation`` that maps every source spelling to
exactly one node. The export itself is not changed.

Two nodes are the same role when ``family_role_key`` gives them the same key, or
when the reviewed alias file maps one to the other. The node with a MAXQDA code
is kept. A merged node that has children must have every child merged too, so no
concept is lost silently. ``canonical_parents`` moves an existing node under a
new parent, and declares supplemental nodes, which the import creates on demand
and which are not part of the returned taxonomy.

This module makes no API calls and writes no files. Usage, from the chronotopi
notebook::

    augmentation = augment_family_taxonomy(taxonomy)
    taxonomy = augmentation.taxonomy
"""

from __future__ import annotations

from dataclasses import replace
from types import MappingProxyType

from family_taxonomy.keys import family_role_code, family_role_key
from family_taxonomy.model import (
    FamilyRole,
    FamilyTaxonomyError,
    FamilyTaxonomySynonyms,
)
from family_taxonomy.roles import FamilyAugmentation
from family_taxonomy.synonyms import load_family_taxonomy_synonyms
from taxonomy import (
    Hierarchy,
    Taxonomy,
    TaxonomyOccurrence,
    _extract_key,
    _label_key,
    occurrences_for,
    parent_first_occurrences,
)

FAMILY_ROOT_KEY = "f"


def _family_root_index(occurrences: list[TaxonomyOccurrence]) -> int:
    """Return the index of the top-level ``F – Familie`` node."""
    for index, occurrence in enumerate(occurrences):
        if (
            occurrence.parent_index is None
            and _label_key(_extract_key(occurrence.label)) == FAMILY_ROOT_KEY
        ):
            return index
    raise FamilyTaxonomyError("The taxonomy has no 'F – Familie' branch")


def _branch_indexes(
    occurrences: list[TaxonomyOccurrence], root_index: int
) -> list[int]:
    """Return the indexes of the branch root and all its descendants, in list order."""
    members = {root_index}
    for index, occurrence in enumerate(occurrences):
        if occurrence.parent_index in members:
            members.add(index)
    return sorted(members)


def _canonical_indexes(
    occurrences: list[TaxonomyOccurrence], branch: list[int]
) -> dict[str, int]:
    """Pick one node per role key, preferring the node that has a MAXQDA code.

    Raises ``FamilyTaxonomyError`` when two nodes of one key both have a code.
    """
    chosen: dict[str, int] = {}
    for index in branch:
        label = occurrences[index].label
        key = family_role_key(label)
        previous = chosen.get(key)
        if previous is None:
            chosen[key] = index
            continue
        previous_label = occurrences[previous].label
        previous_coded = family_role_code(previous_label) is not None
        coded = family_role_code(label) is not None
        if coded and previous_coded:
            raise FamilyTaxonomyError(
                f"Family labels {previous_label!r} and {label!r} are ambiguous"
            )
        if coded:
            chosen[key] = index
    return chosen


def _merged_indexes(
    occurrences: list[TaxonomyOccurrence],
    branch: list[int],
    canonical: dict[str, int],
    synonyms: FamilyTaxonomySynonyms,
) -> dict[int, int]:
    """Map each duplicate node to the node it merges into.

    A node is a duplicate when another node has its key and wins, or when a
    reviewed alias maps it to a different node. Raises ``FamilyTaxonomyError``
    for an alias whose target is not a node of the branch.
    """
    merged: dict[int, int] = {}
    for index in branch:
        key = family_role_key(occurrences[index].label)
        if canonical[key] != index:
            merged[index] = canonical[key]
            continue
        target = synonyms.aliases.get(key)
        if target is None or family_role_key(target) == key:
            continue
        target_index = canonical.get(family_role_key(target))
        if target_index is None:
            raise FamilyTaxonomyError(
                f"Family alias {occurrences[index].label!r} maps to {target!r}, "
                "which is not in the F branch"
            )
        merged[index] = target_index
    return merged


def _check_children_merged(
    occurrences: list[TaxonomyOccurrence], merged: dict[int, int]
) -> None:
    """Reject a merged node that has a child that is kept."""
    for index, occurrence in enumerate(occurrences):
        if occurrence.parent_index in merged and index not in merged:
            parent = occurrences[occurrence.parent_index]
            raise FamilyTaxonomyError(
                f"Family node {parent.label!r} is merged into another node, but its "
                f"child {occurrence.label!r} has no alias"
            )


def _reparent(
    occurrences: list[TaxonomyOccurrence],
    canonical: dict[str, int],
    synonyms: FamilyTaxonomySynonyms,
) -> list[TaxonomyOccurrence]:
    """Move existing nodes under the parents named in ``canonical_parents``."""
    result = list(occurrences)
    for label, parent_label in synonyms.canonical_parents.items():
        index = canonical.get(family_role_key(label))
        if index is None:
            continue
        parent_index = canonical.get(family_role_key(parent_label))
        if parent_index is None:
            raise FamilyTaxonomyError(
                f"Canonical parent {parent_label!r} of {label!r} is not in the F branch"
            )
        result[index] = replace(result[index], parent_index=parent_index)
    return result


def _without(
    occurrences: list[TaxonomyOccurrence], removed: set[int]
) -> list[TaxonomyOccurrence]:
    """Drop ``removed`` occurrences and remap the remaining parent indexes."""
    new_index: dict[int, int] = {}
    for old_index in range(len(occurrences)):
        if old_index not in removed:
            new_index[old_index] = len(new_index)
    return [
        replace(
            occurrence,
            parent_index=(
                None
                if occurrence.parent_index is None
                else new_index[occurrence.parent_index]
            ),
        )
        for old_index, occurrence in enumerate(occurrences)
        if old_index not in removed
    ]


def _tree_roles(
    occurrences: list[TaxonomyOccurrence], root_index: int
) -> dict[str, FamilyRole]:
    """Return the roles of the F branch of a parent-first occurrence list."""
    branch = _branch_indexes(occurrences, root_index)
    roles: dict[str, FamilyRole] = {}
    for index in branch:
        occurrence = occurrences[index]
        parent = (
            occurrences[occurrence.parent_index].label
            if occurrence.parent_index is not None and index != root_index
            else None
        )
        roles[family_role_key(occurrence.label)] = FamilyRole(
            label=occurrence.label,
            code=family_role_code(occurrence.label),
            parent_label=parent,
            path=occurrence.path,
        )
    return roles


def _add_supplemental_roles(
    roles: dict[str, FamilyRole], synonyms: FamilyTaxonomySynonyms
) -> None:
    """Add the roles of supplemental nodes, each under a node of the tree."""
    for label, parent_label in synonyms.canonical_parents.items():
        key = family_role_key(label)
        if key in roles:
            continue
        parent = roles.get(family_role_key(parent_label))
        if parent is None or parent.supplemental:
            raise FamilyTaxonomyError(
                f"Canonical parent {parent_label!r} of {label!r} is not in the F branch"
            )
        roles[key] = FamilyRole(
            label=label,
            code=None,
            parent_label=parent.label,
            path=parent.path + (label,),
            supplemental=True,
        )


def _canonical_label(roles: dict[str, FamilyRole], target: str, entry: str) -> str:
    """Return the canonical label for an alias target, or raise naming the entry."""
    role = roles.get(family_role_key(target))
    if role is None:
        raise FamilyTaxonomyError(
            f"Family synonym {entry!r} has target {target!r}, which is not a family role"
        )
    return role.label


def augment_family_taxonomy(
    taxonomy: Taxonomy, synonyms: FamilyTaxonomySynonyms | None = None
) -> FamilyAugmentation:
    """Merge the legacy family nodes and return the taxonomy with its lookups.

    ``synonyms`` defaults to the reviewed file. The input taxonomy is not
    changed; the result holds a new one. Raises ``FamilyTaxonomyError`` when the
    taxonomy has no F branch, when two coded nodes share a key, when an alias or
    parent names a node that does not exist, or when a merged node has a child
    that is not merged too.
    """
    synonyms = synonyms or load_family_taxonomy_synonyms()
    occurrences = occurrences_for(taxonomy)
    root_index = _family_root_index(occurrences)
    branch = _branch_indexes(occurrences, root_index)
    canonical = _canonical_indexes(occurrences, branch)
    merged = _merged_indexes(occurrences, branch, canonical, synonyms)
    _check_children_merged(occurrences, merged)

    old_labels = {index: occurrences[index].label for index in merged}
    old_targets = {index: occurrences[target].label for index, target in merged.items()}
    edited = _reparent(occurrences, canonical, synonyms)
    kept = parent_first_occurrences(_without(edited, set(merged)))
    result = Taxonomy(Hierarchy.from_occurrences(kept), tuple(kept))
    result.validate_unique_labels()

    new_root = _family_root_index(kept)
    roles = _tree_roles(kept, new_root)
    _add_supplemental_roles(roles, synonyms)

    aliases: dict[str, str] = {}
    for index, label in old_labels.items():
        aliases[family_role_key(label)] = _canonical_label(
            roles, old_targets[index], label
        )
    for key, target in synonyms.aliases.items():
        aliases[key] = _canonical_label(roles, target, key)
    relations = {
        key: _canonical_label(roles, target, key)
        for key, target in synonyms.metadata_relations.items()
    }
    suffixes = {
        key: _canonical_label(roles, target, key)
        for key, target in synonyms.role_suffixes.items()
    }
    return FamilyAugmentation(
        taxonomy=result,
        roles=MappingProxyType(roles),
        aliases=MappingProxyType(aliases),
        metadata_relations=MappingProxyType(relations),
        role_suffixes=MappingProxyType(suffixes),
    )
