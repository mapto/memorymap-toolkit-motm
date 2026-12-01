"""Taxonomy data types, category icons, and tree walkers."""

from __future__ import annotations

from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Iterable, Mapping, Sequence

from taxonomy.keys import ROOT_KEY

# Default icons for root categories.  Extend this dict to add icons for
# categories that don't have an abbreviation prefix.
ROOT_ICONS: dict[str, str] = {
    "GO": "fa-map-marker-alt",
    "TO": "fa-route",
    "OZ": "fa-clock",
    "SR": "fa-building",
    "LL": "fa-road",
    "AS": "fa-exclamation-triangle",
    "VM": "fa-bus",
    "F": "fa-people-arrows",
    "EO": "fa-landmark",
    "NR": "fa-tree",
    "Zeitangaben": "fa-calendar",
    "Personae": "fa-user",
    "Kultureme": "fa-palette",
    "Figuren": "fa-theater-masks",
    "Religion": "fa-pray",
    "Zionismus": "fa-star-of-david",
    "Erinnerung": "fa-brain",
    "Identität": "fa-id-badge",
    "Jeckes": "fa-users",
    "'Ostjuden'": "fa-users",
    "code-switching": "fa-language",
    "Sprache(n)": "fa-language",
    "neue Heimat": "fa-house-flag",
    "alte Heimat": "fa-home",
    "Reise zurück": "fa-undo-alt",
    "Dokumentation": "fa-file-alt",
    "Generation": "fa-people-group",
    "Hilfe/Unterstützung": "fa-hands-helping",
    "Hilfe / Unterstützung": "fa-hands-helping",
    "Bemühungen um Auswanderung": "fa-passport",
    "Emotionen (Thematisierung)": "fa-heart",
    "Spuk": "fa-ghost",
    "Patriotismus (Vaterland)": "fa-flag",
    "Patriotismus (deutsch)": "fa-shield",
    "Erzählmodus": "fa-book",
    "'Ostjuden' / 'Jeckes' (Diskurs)": "fa-people-group",
    "Erinnerung (Diskurs)": "fa-comments",
    "Dinge / Objekte": "fa-cube",
    "Positionierung": "fa-compass",
}


class TaxonomyError(ValueError):
    """Raised when the source taxonomy cannot provide stable concept IDs."""


@dataclass(frozen=True)
class TaxonomyNode:
    """One taxonomy occurrence with a stable, top-level-scoped identity."""

    key: tuple[str, ...]
    label: str
    parent_key: tuple[str, ...] | None
    top_level: str
    icon: str = ""


@dataclass(frozen=True)
class TaxonomyOccurrence:
    """One source-tree occurrence, retaining its path and parent occurrence."""

    label: str
    parent_index: int | None
    top_level: str
    path: tuple[str, ...]


@dataclass(frozen=True)
class Hierarchy:
    """Immutable label-keyed tree: each label maps to its child labels.

    ``children`` maps ``ROOT_KEY`` to the top-level labels and every other label
    to a tuple of its child labels. The constructor accepts any mapping of
    iterables and stores a read-only copy with tuple values, so a ``Hierarchy``
    cannot be changed after construction. Labels repeated in different branches
    share one entry; use ``TaxonomyOccurrence`` to tell them apart.

    >>> h = Hierarchy({ROOT_KEY: ["A"], "A": ["B"]})
    >>> h.roots()
    ('A',)
    >>> h.children_of("A")
    ('B',)
    >>> h.children_of("unknown")
    ()
    >>> "A" in h, "unknown" in h
    (True, False)
    """

    children: Mapping[str, Sequence[str]] = field(default_factory=dict)

    def __post_init__(self) -> None:
        frozen = {label: tuple(kids) for label, kids in self.children.items()}
        object.__setattr__(self, "children", MappingProxyType(frozen))

    @classmethod
    def from_occurrences(cls, occurrences: Sequence[TaxonomyOccurrence]) -> Hierarchy:
        """Build the label-keyed tree from occurrences listed parents first.

        Every label gets an entry, with an empty tuple for a leaf. Repeated
        labels share one entry, so uniqueness is checked separately by
        ``Taxonomy.validate_unique_labels``.
        """
        children: dict[str, list[str]] = {ROOT_KEY: []}
        for occurrence in occurrences:
            if occurrence.parent_index is None:
                children[ROOT_KEY].append(occurrence.label)
            else:
                parent = occurrences[occurrence.parent_index]
                children.setdefault(parent.label, []).append(occurrence.label)
            children.setdefault(occurrence.label, [])
        return cls(children)

    def children_of(self, label: str) -> tuple[str, ...]:
        """Return the child labels of ``label``, or ``()`` for a leaf or unknown label."""
        return tuple(self.children.get(label, ()))

    def roots(self) -> tuple[str, ...]:
        """Return the top-level labels."""
        return self.children_of(ROOT_KEY)

    def items(self) -> Iterable[tuple[str, Sequence[str]]]:
        """Return ``(label, children)`` pairs, including the ``ROOT_KEY`` entry."""
        return self.children.items()

    def without(self, labels: Iterable[str]) -> Hierarchy:
        """Return a new tree with ``labels`` removed as nodes and as children."""
        removed = set(labels)
        return Hierarchy(
            {
                node: tuple(child for child in kids if child not in removed)
                for node, kids in self.children.items()
                if node not in removed
            }
        )

    def __contains__(self, label: object) -> bool:
        return label in self.children


def _walk_leaves(tree: Hierarchy, node: str) -> list[str]:
    """Recursively collect all leaf labels under *node*."""
    children = tree.children_of(node)
    if not children:
        return [node]
    leaves: list[str] = []
    for child in children:
        leaves.extend(_walk_leaves(tree, child))
    return leaves


def _walk_all_nodes(tree: Hierarchy, node: str, root: str, out: dict[str, str]) -> None:
    """Recursively map every descendant of *node* to *root*."""
    for child in tree.children_of(node):
        out[child] = root
        _walk_all_nodes(tree, child, root, out)
