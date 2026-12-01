"""Family-role helpers for :mod:`taxonomy_import`.

``taxonomy_import`` persists the taxonomy and keeps the resulting IDs in a
``TaxonomyImport``. The functions here read and extend that object for the F
(Familie) branch: they map a role to its concept ID, create a supplemental role
under its parent on demand, and build label resolvers for belege and events. They
live in their own module to keep ``taxonomy_import`` within the module size
limit. The functions only call ``imported.create_concept`` to write.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING

from family_taxonomy.keys import family_role_key
from family_taxonomy.model import FamilyRole
from family_taxonomy.roles import FamilyAugmentation
from taxonomy import TaxonomyError, TaxonomyNode, _extract_key, _label_key

if TYPE_CHECKING:
    from taxonomy_import import TaxonomyImport


def family_node_keys(
    nodes: list[TaxonomyNode], family: FamilyAugmentation | None
) -> dict[str, tuple[str, ...]]:
    """Map each family role key to its node key among the F nodes.

    Raises ``TaxonomyError`` when a role of the MAXQDA tree has no node, which
    means the augmentation was built for a different taxonomy.
    """
    if family is None:
        return {}
    f_key = _label_key("F")
    node_keys = {
        family_role_key(node.label): node.key
        for node in nodes
        if _label_key(_extract_key(node.top_level)) == f_key
    }
    keys: dict[str, tuple[str, ...]] = {}
    for key, role in family.roles.items():
        if role.supplemental:
            continue
        node_key = node_keys.get(key)
        if node_key is None:
            raise TaxonomyError(
                f"Family role {role.label!r} is not in the F branch of the taxonomy"
            )
        keys[key] = node_key
    return keys


def concept_for_family_role(
    imported: TaxonomyImport, role: FamilyRole | None, *, create: bool = False
) -> int | None:
    """Return the concept ID of a family role, or None when it has none yet.

    A role of the MAXQDA tree has an ID once the F branch is imported. A
    supplemental role has one after it was created. With ``create`` set, a
    missing supplemental role is created under its parent, which is the only
    write this function makes. Raises ``TaxonomyError`` when the parent has no
    ID or the creator returns none.
    """
    if role is None:
        return None
    key = family_role_key(role.label)
    node_key = imported.family_keys.get(key)
    if node_key is not None:
        return imported.ids_by_key[node_key]
    if not role.supplemental or not create or role.parent_label is None:
        return None

    parent_node_key = imported.family_keys.get(family_role_key(role.parent_label))
    if parent_node_key is None:
        raise TaxonomyError(
            f"No imported family parent {role.parent_label!r} for {role.label!r}"
        )
    identity = ("f", "supplemental", key)
    concept_id = imported.create_concept(
        role.label, parent_id=imported.ids_by_key[parent_node_key], identity=identity
    )
    if concept_id is None:
        raise TaxonomyError(f"Could not create supplemental family {role.label!r}")
    imported.nodes_by_key[identity] = TaxonomyNode(
        key=identity,
        label=role.label,
        parent_key=parent_node_key,
        top_level=imported.nodes_by_key[parent_node_key].top_level,
    )
    imported.ids_by_key[identity] = concept_id
    imported.family_keys[key] = identity
    return concept_id


def family_concept_resolver(
    imported: TaxonomyImport,
    fallback: Callable[[str], int | None],
    *,
    create: bool = False,
) -> Callable[[str], int | None]:
    """Return a label resolver that tries family roles before ``fallback``.

    Belege topics and event categories use it, so a family spelling such as
    ``Groeltern m`` becomes the MAXQDA family concept. With ``create`` set, a
    known supplemental role is created on first use.
    """
    family_lookup = (
        imported.ensure_family_concept if create else imported.resolve_family_role
    )

    def resolve(label: str) -> int | None:
        return family_lookup(label) or fallback(label)

    return resolve
