"""Family roles of the relatives named in the metadati family tables.

A metadati workbook lists the relatives of its main person with a relation label
such as ``Mutter``. The chronotopi workbook of that person has one sheet per
relative, and each sheet name resolves to a Personae person. ``relative_roles``
joins the two: it maps the Personae label of each relative to the canonical
family role, so the events of that sheet can carry the role as a concept.

The function makes no API calls. A relative with an unknown relation label, or
no usable name, is left out.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Iterable, Mapping

from family_taxonomy.model import FamilyTaxonomyError
from family_taxonomy.roles import FamilyAugmentation
from metadati import read_person_record
from models import MetadatiRecord
from person_taxonomy import (
    _metadata_name_variants,
    metadata_workbook_name,
    person_taxonomy_key,
)


def relative_roles(
    records: Iterable[MetadatiRecord],
    person_aliases: Mapping[str, str],
    family: FamilyAugmentation,
) -> dict[str, str]:
    """Map each relative's Personae label to the label of their family role.

    ``person_aliases`` is ``augment_personae_taxonomy(...).aliases``. A name
    variant that is not an alias is ignored, and so is a relation that
    ``family.resolve_relation`` does not know. A person who is listed twice with
    different roles keeps the first role.
    """
    roles: dict[str, str] = {}
    for record in records:
        for relative in record.family:
            role = family.resolve_relation(str(relative.get("relation") or ""))
            if role is None:
                continue
            for variant in _metadata_name_variants(relative):
                label = person_aliases.get(person_taxonomy_key(variant))
                if label:
                    roles.setdefault(label, role.label)
                    break
    return roles


def relative_roles_for_overview(
    overview: Mapping[str, Iterable[str]],
    data_root: str | Path,
    person_aliases: Mapping[str, str],
    family: FamilyAugmentation,
) -> dict[str, str]:
    """Read the metadati workbook of each chronotopi workbook and map its relatives.

    ``overview`` maps chronotopi workbook paths to sheet names, as the chronotopi
    notebook builds it, and each workbook is paired with its metadati workbook by
    name under ``data_root``, the way ``augment_personae_taxonomy`` pairs them.
    Reads the workbooks and makes no API call. Raises ``FamilyTaxonomyError`` when
    a workbook has no metadati partner. See ``relative_roles`` for the result.
    """
    records = []
    for workbook in sorted(overview):
        name = metadata_workbook_name(workbook)
        if name is None:
            raise FamilyTaxonomyError(
                f"No metadata workbook is paired with chronotopi source {workbook!r}"
            )
        records.append(read_person_record(Path(data_root) / name))
    return relative_roles(records, person_aliases, family)


def relative_role_resolver(
    roles: Mapping[str, str],
    person_aliases: Mapping[str, str],
    concept_for_role: Callable[[str], int | None],
) -> Callable[[str], int | None]:
    """Return a resolver from a chronotopi sheet name to its relative's role concept.

    The sheet name goes through ``person_aliases`` to a Personae label, which
    ``roles`` (from ``relative_roles``) maps to a role label, and
    ``concept_for_role`` turns that label into a concept ID. The resolver returns
    None for a sheet that is not a known relative, so the main person's events
    get no role. ``EventResolvers.relative_role_concept_resolver`` takes it.
    """

    def resolve(protagonist: str) -> int | None:
        label = person_aliases.get(person_taxonomy_key(protagonist))
        role = roles.get(label) if label else None
        return concept_for_role(role) if role else None

    return resolve
