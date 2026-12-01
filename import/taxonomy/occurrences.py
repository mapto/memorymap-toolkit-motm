"""Editing helpers for a taxonomy's occurrence list.

A label-keyed ``Hierarchy`` cannot tell repeated labels apart, and branch
augmentation moves nodes between parents. Both ``person_taxonomy`` and
``family_taxonomy`` therefore edit a taxonomy as a list of
``TaxonomyOccurrence`` records. ``occurrences_for`` returns a new editable
list, and ``parent_first_occurrences`` restores the parent-before-child order
that ``Taxonomy.concept_nodes`` needs after an edit. The caller then builds
``Taxonomy(Hierarchy.from_occurrences(occurrences), tuple(occurrences))``.

The helpers do not call the API or touch the filesystem. Malformed parent
links, cycles, and unreachable nodes raise ``TaxonomyError``.
"""

from __future__ import annotations

from typing import Sequence

from taxonomy.model import TaxonomyError, TaxonomyOccurrence
from taxonomy.tree import Taxonomy


def occurrences_for(taxonomy: Taxonomy) -> list[TaxonomyOccurrence]:
    """Return a new list of the taxonomy's occurrences.

    A taxonomy loaded from a Mermaid file already carries occurrences, which keep
    repeated labels apart. A taxonomy built only from a label hierarchy has none,
    so they are rebuilt from ``concept_nodes()``, which yields parents first. The
    list is always new, so augmentation can append to it without changing the
    caller's taxonomy. Raises ``TaxonomyError`` if a node's parent is missing
    from the rebuild.
    """
    if taxonomy.occurrences:
        return list(taxonomy.occurrences)

    occurrences: list[TaxonomyOccurrence] = []
    indexes_by_key = {}
    for node in taxonomy.concept_nodes():
        parent_index = indexes_by_key.get(node.parent_key)
        if node.parent_key is not None and parent_index is None:
            raise TaxonomyError(
                f"Could not reconstruct the parent for taxonomy node {node.label!r}"
            )
        if parent_index is None:
            path = (node.label,)
        else:
            path = occurrences[parent_index].path + (node.label,)
        occurrences.append(
            TaxonomyOccurrence(
                label=node.label,
                parent_index=parent_index,
                top_level=node.top_level,
                path=path,
            )
        )
        indexes_by_key[node.key] = len(occurrences) - 1
    return occurrences


def _children_by_parent(
    occurrences: Sequence[TaxonomyOccurrence],
) -> tuple[dict[int, list[int]], list[int]]:
    """Group occurrence indexes by parent, and list the root indexes.

    Raises ``TaxonomyError`` when a parent index is outside the list.
    """
    children: dict[int, list[int]] = {}
    roots: list[int] = []
    for index, occurrence in enumerate(occurrences):
        if occurrence.parent_index is None:
            roots.append(index)
            continue
        if not 0 <= occurrence.parent_index < len(occurrences):
            raise TaxonomyError(
                f"Taxonomy node {occurrence.label!r} has an invalid parent index"
            )
        children.setdefault(occurrence.parent_index, []).append(index)
    return children, roots


def _placed_occurrence(
    occurrence: TaxonomyOccurrence,
    ordered: Sequence[TaxonomyOccurrence],
    new_indexes: dict[int, int],
) -> TaxonomyOccurrence:
    """Return ``occurrence`` rewritten for its place in the reordered list.

    A root keeps its own ``top_level``. A child takes its parent's ``top_level``
    and extends the parent's path. Raises ``TaxonomyError`` when the parent has
    not been placed yet.
    """
    if occurrence.parent_index is None:
        return TaxonomyOccurrence(
            label=occurrence.label,
            parent_index=None,
            top_level=occurrence.top_level,
            path=(occurrence.label,),
        )
    parent_index = new_indexes.get(occurrence.parent_index)
    if parent_index is None:
        raise TaxonomyError(
            f"Could not reindex parent for taxonomy node {occurrence.label!r}"
        )
    parent = ordered[parent_index]
    return TaxonomyOccurrence(
        label=occurrence.label,
        parent_index=parent_index,
        top_level=parent.top_level,
        path=parent.path + (occurrence.label,),
    )


def parent_first_occurrences(
    occurrences: Sequence[TaxonomyOccurrence],
) -> list[TaxonomyOccurrence]:
    """Reindex occurrences so each parent precedes its children.

    An edit can move a node under a parent that was appended later in the list,
    which breaks parent-first order. The ``concept_nodes`` walk needs each
    parent's index to be smaller than its children's, so this walks the tree from
    the roots and rewrites ``parent_index``, ``top_level``, and ``path`` for the
    new order. It raises ``TaxonomyError`` for an invalid parent index, a cycle,
    or a node that cannot be reached from a root.
    """
    children, roots = _children_by_parent(occurrences)
    ordered: list[TaxonomyOccurrence] = []
    new_indexes: dict[int, int] = {}
    visiting: set[int] = set()

    def visit(index: int) -> None:
        """Append one occurrence, then recurse into its children.

        Reaching a node that is still on the current walk means a cycle. Reaching
        a node that was already placed means it has two paths. Either case raises
        ``TaxonomyError``.
        """
        if index in visiting:
            raise TaxonomyError("Taxonomy contains a parent cycle")
        if index in new_indexes:
            raise TaxonomyError(
                f"Taxonomy occurrence {occurrences[index].label!r} has multiple paths"
            )
        visiting.add(index)
        placed = _placed_occurrence(occurrences[index], ordered, new_indexes)
        new_indexes[index] = len(ordered)
        ordered.append(placed)
        for child_index in children.get(index, []):
            visit(child_index)
        visiting.remove(index)

    for root_index in roots:
        visit(root_index)
    if len(ordered) != len(occurrences):
        raise TaxonomyError(
            "Taxonomy contains an unreachable occurrence or parent cycle"
        )
    return ordered
