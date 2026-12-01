"""Check person aliases against the Personae nodes that are about to be imported.

``taxonomy_import.import_taxonomy`` calls ``validated_person_aliases`` before it
creates any concept, so an invalid alias writes nothing.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping

from person_taxonomy.keys import person_taxonomy_key
from taxonomy import TaxonomyError, TaxonomyNode, _extract_key, _label_key


def validated_person_aliases(
    nodes: Iterable[TaxonomyNode], person_aliases: Mapping[str, str] | None
) -> dict[str, str]:
    """Return the aliases keyed by ``person_taxonomy_key``, or raise.

    Entries with a blank source or target are skipped. Raises ``TaxonomyError``
    for two different targets under one normalized source, and for a target that
    is not a Personae leaf among ``nodes``.
    """
    personae_nodes = [
        node
        for node in nodes
        if _label_key(_extract_key(node.top_level)) == _label_key("Personae")
    ]
    personae_labels = {_label_key(node.label) for node in personae_nodes}
    personae_parent_keys = {
        node.parent_key for node in personae_nodes if node.parent_key is not None
    }
    personae_leaf_labels = {
        _label_key(node.label)
        for node in personae_nodes
        if node.parent_key is not None and node.key not in personae_parent_keys
    }
    normalized: dict[str, str] = {}
    for source, target in (person_aliases or {}).items():
        source_key = person_taxonomy_key(source)
        target_label = target.strip()
        if not source_key or not target_label:
            continue
        previous = normalized.get(source_key)
        if previous and _label_key(previous) != _label_key(target_label):
            raise TaxonomyError(
                f"Conflicting person aliases for {source!r}: {previous!r} and {target_label!r}"
            )
        if _label_key(target_label) not in personae_labels:
            raise TaxonomyError(
                f"Person alias target {target_label!r} is not in the Personae taxonomy"
            )
        if _label_key(target_label) not in personae_leaf_labels:
            raise TaxonomyError(
                f"Person alias target {target_label!r} is not a Personae leaf"
            )
        normalized[source_key] = target_label
    return normalized
