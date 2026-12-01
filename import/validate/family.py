"""Checks of the family roles: the F branch augmentation and the relation labels.

The metadati workbooks name each relative with a relation label, and the family
augmentation maps those labels to roles of the F (Familie) branch. A label that
maps to no role is reported, so the reviewed ``family_taxonomy_synonyms.json``
can be extended. The checks are read-only and make no API calls.
"""

from __future__ import annotations

from collections.abc import Mapping

from family_taxonomy import (
    FamilyAugmentation,
    FamilyTaxonomyError,
    augment_family_taxonomy,
)
from models import MetadatiRecord
from taxonomy import Taxonomy, TaxonomyError
from utils import clean_str
from validate import paths
from validate.report import ERROR, FAMILY, WARNING, Report


def augment_family_dry_run(
    report: Report, taxonomy: Taxonomy
) -> FamilyAugmentation | None:
    """Run the family augmentation in memory and report a failure as an ERROR.

    The augmentation merges the legacy duplicate roles of the F branch and adds
    the supplemental roles from ``family_taxonomy_synonyms.json``. It writes
    nothing. Returns None after one ERROR when the taxonomy or the synonyms are
    rejected, and ``run_checks`` then continues without family roles.
    """
    try:
        return augment_family_taxonomy(taxonomy)
    except (FamilyTaxonomyError, TaxonomyError, OSError, ValueError) as exc:
        report.add(
            ERROR,
            FAMILY,
            "FAMILY-AUGMENT-FAILED",
            f"augmentation failed: {exc}",
            where=paths.display(paths.MAXQDA_TAXONOMY),
        )
        return None


def check_family_relations(
    report: Report,
    family: FamilyAugmentation | None,
    records: Mapping[str, MetadatiRecord],
) -> None:
    """Report each relation label of a metadati family table that has no role.

    Blank relations are skipped. Each label that ``family.resolve_relation`` does
    not know is a WARNING that lists every workbook using it, because the import
    keeps the label as a relationship type but gives it no family concept. Does
    nothing when the augmentation failed.
    """
    if family is None:
        return
    uses: dict[str, list[str]] = {}
    for file_name, record in records.items():
        for relative in record.family:
            relation = clean_str(relative.get("relation"))
            if relation and family.resolve_relation(relation) is None:
                uses.setdefault(relation, []).append(file_name)
    for relation, files in sorted(uses.items()):
        report.add(
            WARNING,
            FAMILY,
            "FAMILY-RELATION-UNKNOWN",
            "the relation label maps to no family role",
            value=relation,
            uses=sorted(set(files)),
            hint="add it to metadata_relations in family_taxonomy_synonyms.json",
        )
