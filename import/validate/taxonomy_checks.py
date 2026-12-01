"""Checks of the MAXQDA taxonomy and the dry-run taxonomy import.

The dry-run import is the base of the place, sheet, value, and colocation
checks: they ask the resulting ``TaxonomyImport`` how the real import would
resolve a name.
"""

from __future__ import annotations

import itertools
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping

from family_taxonomy import FamilyAugmentation
from locations import taxonomy_label_key
from person_taxonomy import PersonTaxonomyError
from taxonomy import (
    Taxonomy,
    TaxonomyError,
    _extract_key,
    _label_key,
    load_taxonomy,
    parse_mermaid_occurrences,
)
from taxonomy_import import TaxonomyImport, import_taxonomy
from validate import paths
from validate.report import ERROR, TAXONOMY, WARNING, Report


@dataclass(frozen=True)
class LoadedTaxonomy:
    """The MAXQDA taxonomy with the key sets that the later checks use.

    ``go_keys`` holds the normalized labels of the GO (geographical place)
    concepts, and ``labels`` maps every normalized concept label to its display
    form, for suggestions.
    """

    taxonomy: Taxonomy
    go_keys: set[str]
    labels: dict[str, str]


def load_maxqda(report: Report) -> LoadedTaxonomy | None:
    """Load the MAXQDA code system and derive the GO keys and the label table.

    Returns None after one ERROR when the file cannot be loaded, and ``main``
    then stops after the file and header checks.
    """
    try:
        taxonomy = load_taxonomy(paths.MAXQDA_TAXONOMY)
        concept_nodes = taxonomy.concept_nodes()
    except (OSError, TaxonomyError, ValueError) as exc:
        report.add(
            ERROR,
            TAXONOMY,
            "TAXONOMY-UNLOADABLE",
            f"the code system cannot be loaded: {exc}",
            value=paths.MAXQDA_TAXONOMY.name,
            where=paths.display(paths.MAXQDA_TAXONOMY),
        )
        return None
    go_keys = {
        taxonomy_label_key(node.label)
        for node in concept_nodes
        if _label_key(_extract_key(node.top_level)) == _label_key("GO")
    }
    labels = {_label_key(node.label): node.label for node in concept_nodes}
    return LoadedTaxonomy(taxonomy, go_keys, labels)


def taxonomy_label_set(path: Path) -> set[str]:
    return {
        _label_key(occurrence.label) for occurrence in parse_mermaid_occurrences(path)
    }


def check_taxonomy_copies(report: Report) -> None:
    """Compare the MAXQDA code-system copies; only MAXQDA_Code_System.mmd is imported.

    ``MAXQDA_Code_System.mmd`` is the only copy the import reads. The other
    ``*.mmd`` files in data/maxqda/ and the docs copy are not read, so a difference
    would go unnoticed. Each copy is parsed and its label set is compared with the
    used file. A copy that cannot be parsed, or whose labels differ, is a WARNING.
    """
    reference = taxonomy_label_set(paths.MAXQDA_TAXONOMY)
    for copy in [paths.DOCS_TAXONOMY, *sorted(paths.MAXQDA_DIR.glob("*.mmd"))]:
        if copy == paths.MAXQDA_TAXONOMY or not copy.is_file():
            continue
        try:
            labels = taxonomy_label_set(copy)
        except Exception as exc:
            report.add(
                WARNING,
                TAXONOMY,
                "TAXONOMY-COPY-UNPARSEABLE",
                f"the copy cannot be parsed ({exc})",
                value=copy.name,
                where=paths.display(copy),
            )
            continue
        if labels != reference:
            report.add(
                WARNING,
                TAXONOMY,
                "TAXONOMY-COPY-DIFFERS",
                f"the copy differs from {paths.MAXQDA_TAXONOMY.name}, the only file the import reads",
                value=copy.name,
                where=paths.display(copy),
                uses=[
                    f"only in the copy: {', '.join(sorted(labels - reference)[:5]) or '-'}",
                    f"only in the used file: {', '.join(sorted(reference - labels)[:5]) or '-'}",
                ],
            )


def dry_run_import(
    report: Report,
    taxonomy: Taxonomy,
    person_aliases: Mapping[str, str],
    family: FamilyAugmentation | None = None,
) -> TaxonomyImport | None:
    """Run the real import with fake IDs, so resolvers can be queried without writes.

    This calls ``taxonomy_import.import_taxonomy`` with a counter in place of the
    API adapter, so the parent-first ordering, the alias table, and the person
    alias checks are the same as in the import. The returned ``TaxonomyImport`` is
    what the place, sheet, and value checks query. It is None after an ERROR when
    the taxonomy or the Personae aliases are rejected.
    """
    ids = itertools.count(1)

    def create_concept(label: str, **_options: object) -> int:
        return next(ids)

    try:
        importer = import_taxonomy(
            taxonomy, create_concept, person_aliases=dict(person_aliases), family=family
        )
    except (TaxonomyError, PersonTaxonomyError) as exc:
        report.add(
            ERROR,
            TAXONOMY,
            "TAXONOMY-DRY-RUN-FAILED",
            f"the dry-run import failed: {exc}",
            where=paths.display(paths.MAXQDA_TAXONOMY),
        )
        return None
    report.stats.taxonomy_keys = len(importer.ids_by_key)
    return importer
