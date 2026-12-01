"""Merging reviewed person names into the Personae taxonomy.

The chronotopi workbooks name people by sheet, and the metadati workbooks name
the same people and their relatives in their own spellings. This module reads
both, places each person as a leaf under the surname branch of the metadata
record associated with their chronotopi workbook, and returns the aliases that
map every source spelling to that leaf. Grouping follows the workbook
association in the reviewed JSON, not a surname parsed from a label.

The result feeds ``taxonomy_import.import_taxonomy``, which creates the API
concepts. This module makes no API calls and writes no files; it reads the
metadati workbooks from ``data_root``. The metadati package is imported inside
``augment_personae_taxonomy`` rather than at module level, because metadati
imports ``api_client``, which imports this package; a module-level import would
form an import cycle.

Usage, from the chronotopi notebook::

    augmentation = augment_personae_taxonomy(taxonomy, overview, data_root=root)
    taxonomy = augmentation.taxonomy
    person_aliases = augmentation.aliases
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from person_taxonomy.hierarchy import (
    _hierarchy_from_occurrences,
    _is_collective_label,
    _is_personae_occurrence,
)
from person_taxonomy.keys import _clean_name, is_placeholder_name, person_taxonomy_key
from person_taxonomy.model import (
    PersonName,
    PersonTaxonomyError,
    PersonTaxonomySynonyms,
)
from person_taxonomy.names import _existing_person_variants, _metadata_name_variants
from person_taxonomy.result import (
    PersonaeAugmentation,
    _normalized_aliases,
    _personae_leaf_labels,
)
from person_taxonomy.synonyms import load_person_taxonomy_synonyms
from taxonomy import (
    Taxonomy,
    TaxonomyOccurrence,
    _extract_key,
    _label_key,
    occurrences_for,
    parent_first_occurrences,
)


@dataclass(frozen=True)
class _SourceBranch:
    """The metadata surname branch and the people one chronotopi workbook feeds."""

    family_name: str
    labels: frozenset[str]


class _PersonaeMerger:
    """Mutable state for one merge of metadata and chronotopi people into Personae.

    ``augment_personae_taxonomy`` runs the steps in order. The state they share,
    such as the occurrence list, the alias table, and the person indexes, lives on
    the instance, so each step stays small.
    """

    def __init__(
        self,
        taxonomy: Taxonomy,
        config: PersonTaxonomySynonyms,
        read_person_record: Callable[[Path], Any],
    ) -> None:
        self.config = config
        self.read_person_record = read_person_record
        self.aliases: dict[str, str] = dict(config.aliases)
        self.explicit_alias_keys = set(self.aliases)
        self.referenced_alias_keys: set[str] = set()
        self.occurrences = occurrences_for(taxonomy)
        self.personae_root_index = self._find_or_add_personae_root()
        self.parent_indexes: set[int] = {
            occurrence.parent_index
            for occurrence in self.occurrences
            if occurrence.parent_index is not None
        }
        self.person_labels: dict[str, str] = {}
        self.personae_labels: dict[str, int] = {}
        self.person_family_by_key: dict[str, str] = {}
        self.family_people: dict[str, set[str]] = {}
        self.source_family_people: dict[str, _SourceBranch] = {}

    @property
    def personae_root(self) -> TaxonomyOccurrence:
        return self.occurrences[self.personae_root_index]

    def _find_or_add_personae_root(self) -> int:
        """Return the index of the top-level Personae node, adding it if missing."""
        for index, occurrence in enumerate(self.occurrences):
            if occurrence.parent_index is None and _label_key(
                _extract_key(occurrence.label)
            ) == _label_key("Personae"):
                return index
        self.occurrences.append(
            TaxonomyOccurrence(
                label="Personae",
                parent_index=None,
                top_level="Personae",
                path=("Personae",),
            )
        )
        return len(self.occurrences) - 1

    def register_alias(self, source: str, target: str) -> None:
        """Map a source spelling to a Personae person, keeping reviewed entries.

        Sheet names, metadata spellings, and existing leaves reach the same leaf
        through these aliases. Entries from the synonym JSON are never replaced,
        and empty names are ignored. A spelling already mapped to a different
        person raises ``PersonTaxonomyError`` instead of guessing.
        """
        source_key = person_taxonomy_key(source)
        target_label = _clean_name(target)
        if not source_key or not target_label or source_key in self.explicit_alias_keys:
            return
        previous = self.aliases.get(source_key)
        if previous and person_taxonomy_key(previous) != person_taxonomy_key(
            target_label
        ):
            raise PersonTaxonomyError(
                f"Source name {source!r} maps to both {previous!r} and {target_label!r}"
            )
        self.aliases[source_key] = target_label

    def alias_target(self, source: str) -> str | None:
        """Return the alias target for a source spelling, or None if unmapped.

        Each successful lookup marks the key as referenced. At the end, an alias
        whose target is not a Personae leaf is dropped if it was never looked up;
        a referenced one raises instead.
        """
        key = person_taxonomy_key(source)
        target = self.aliases.get(key)
        if target is not None:
            self.referenced_alias_keys.add(key)
        return target

    def index_existing_people(self) -> None:
        """Index the Personae leaves already in the taxonomy and their spellings."""
        personae_occurrences = [
            (index, occurrence)
            for index, occurrence in enumerate(self.occurrences)
            if _is_personae_occurrence(occurrence)
        ]
        for index, occurrence in personae_occurrences:
            key = person_taxonomy_key(occurrence.label)
            if key:
                self.personae_labels.setdefault(key, index)
            if (
                index == self.personae_root_index
                or index in self.parent_indexes
                or _is_collective_label(occurrence.label)
            ):
                continue
            if (
                key in self.person_labels
                and self.person_labels[key] != occurrence.label
            ):
                raise PersonTaxonomyError(
                    f"Personae labels normalize to the same person name: {self.person_labels[key]!r} and {occurrence.label!r}"
                )
            self.person_labels[key] = occurrence.label
            for variant in _existing_person_variants(occurrence.label):
                self.register_alias(variant, occurrence.label)

    def ensure_family_branch(self, family_name: str) -> int:
        """Return the index of the family branch under Personae, creating it.

        A branch is matched by its label after taxonomy label normalization. Two
        matches raise ``PersonTaxonomyError``, and so does a family name that
        already belongs to a different Personae node, such as a person leaf.
        """
        family_key = _label_key(family_name)
        matches = [
            index
            for index, occurrence in enumerate(self.occurrences)
            if occurrence.parent_index == self.personae_root_index
            and _label_key(occurrence.label) == family_key
        ]
        if len(matches) > 1:
            raise PersonTaxonomyError(
                f"Multiple Personae family branches match {family_name!r}"
            )
        if matches:
            return matches[0]
        normalized_family = person_taxonomy_key(family_name)
        if normalized_family in self.personae_labels:
            raise PersonTaxonomyError(
                f"Cannot create family branch {family_name!r}; a different Personae node already uses that label"
            )
        index = len(self.occurrences)
        root = self.personae_root
        self.occurrences.append(
            TaxonomyOccurrence(
                label=family_name,
                parent_index=self.personae_root_index,
                top_level=root.top_level,
                path=root.path + (family_name,),
            )
        )
        self.personae_labels[normalized_family] = index
        self.parent_indexes.add(index)
        return index

    def ensure_person(self, family_name: str, label: str) -> str:
        """Return the canonical leaf label for a person, filed under a family.

        A person who already exists in Personae is moved under ``family_name``
        when needed, so each person keeps one leaf. Raises ``PersonTaxonomyError``
        for an empty label, a label that names a branch or collective node, or a
        person already assigned to a different family during this run.
        """
        clean_label = _clean_name(label)
        key = person_taxonomy_key(clean_label)
        if not key:
            raise PersonTaxonomyError("A Personae person label cannot be empty")
        if key in self.person_labels:
            return self._file_existing_person(key, family_name)
        if key in self.personae_labels:
            existing = self.occurrences[self.personae_labels[key]]
            raise PersonTaxonomyError(
                f"Person label {clean_label!r} collides with an existing "
                f"Personae branch or collective label at {' > '.join(existing.path)!r}"
            )

        parent_index = self.ensure_family_branch(family_name)
        parent = self.occurrences[parent_index]
        index = len(self.occurrences)
        self.occurrences.append(
            TaxonomyOccurrence(
                label=clean_label,
                parent_index=parent_index,
                top_level=parent.top_level,
                path=parent.path + (clean_label,),
            )
        )
        self.person_labels[key] = clean_label
        self.personae_labels[key] = index
        self.person_family_by_key[key] = family_name
        return clean_label

    def _file_existing_person(self, key: str, family_name: str) -> str:
        """File an existing Personae leaf under a family, refusing a second family."""
        canonical = self.person_labels[key]
        assigned_family = self.person_family_by_key.get(key)
        if assigned_family is not None and person_taxonomy_key(
            assigned_family
        ) != person_taxonomy_key(family_name):
            raise PersonTaxonomyError(
                f"Person {canonical!r} is assigned to both the "
                f"{assigned_family!r} and {family_name!r} family branches"
            )
        parent_index = self.ensure_family_branch(family_name)
        existing_index = self.personae_labels[key]
        existing = self.occurrences[existing_index]
        if existing.parent_index != parent_index:
            parent = self.occurrences[parent_index]
            self.occurrences[existing_index] = TaxonomyOccurrence(
                label=existing.label,
                parent_index=parent_index,
                top_level=parent.top_level,
                path=parent.path + (existing.label,),
            )
        self.person_family_by_key[key] = family_name
        return canonical

    def canonical_metadata_name(self, person: Mapping) -> str | None:
        """Return the reviewed or constructed label for a metadata person.

        A reviewed alias for any spelling of the person wins. Otherwise the label
        is ``Surname, Given`` from the record, or None when either part is a
        placeholder, so an unnamed relative creates no leaf.
        """
        for variant in _metadata_name_variants(person):
            target = self.alias_target(variant)
            if target:
                return target
        given_name = _clean_name(person.get("given_name"))
        family_name = _clean_name(person.get("family_name"))
        if not is_placeholder_name(given_name) and not is_placeholder_name(family_name):
            return PersonName(family_name=family_name, given_name=given_name).label
        return None

    def add_metadata_person(self, person: Mapping, family_name: str) -> str | None:
        """Add one metadata person under a family and register their spellings.

        Returns the canonical leaf label, or None for an unnamed person, which is
        skipped. Every spelling in the record becomes an alias, so a sheet that
        uses the same spelling resolves to this leaf.
        """
        label = self.canonical_metadata_name(person)
        if not label:
            return None
        canonical = self.ensure_person(family_name, label)
        self.register_alias(canonical, canonical)
        for variant in _metadata_name_variants(person):
            self.register_alias(variant, canonical)
        return canonical

    def sheet_person(self, sheet_name: str, family_name: str) -> str | None:
        """Resolve one chronotopi sheet name to a Personae leaf under a family.

        Sheets starting with an underscore, and empty names, are skipped and
        return None.
        """
        source_name = _clean_name(sheet_name)
        if not source_name or source_name.startswith("_"):
            return None
        target = self.alias_target(source_name)
        if not target:
            target = self.person_labels.get(person_taxonomy_key(source_name))
        if not target:
            target = source_name
        canonical = self.ensure_person(family_name, target)
        self.register_alias(source_name, canonical)
        return canonical

    def add_chronotopi_workbook(
        self, workbook_path: str | Path, sheet_names: Sequence[str], source_root: Path
    ) -> None:
        """Place one chronotopi workbook's people under its metadata surname branch."""
        workbook_name = Path(str(workbook_path)).name
        metadata_name = self.config.metadata_workbook_for(workbook_name)
        if not metadata_name:
            raise PersonTaxonomyError(
                f"No metadata workbook is configured for chronotopi source {workbook_name!r}"
            )
        metadata_path = source_root / metadata_name
        if not metadata_path.is_file():
            raise PersonTaxonomyError(
                f"Metadata workbook for {workbook_name!r} was not found: {metadata_path}"
            )
        record = self.read_person_record(metadata_path)
        family_name = _clean_name(record.person.get("family_name"))
        if is_placeholder_name(family_name):
            raise PersonTaxonomyError(
                f"Metadata record {metadata_name!r} has no usable main-person surname for its Personae family branch"
            )

        people = self.family_people.setdefault(family_name, set())
        source_people: set[str] = set()
        for person in [record.person, *record.family]:
            label = self.add_metadata_person(person, family_name)
            if label:
                people.add(label)
                source_people.add(label)
        for sheet_name in sheet_names:
            canonical = self.sheet_person(sheet_name, family_name)
            if canonical:
                people.add(canonical)
                source_people.add(canonical)
        self.source_family_people[workbook_name] = _SourceBranch(
            family_name=family_name, labels=frozenset(source_people)
        )

    def add_chronotopi_workbooks(
        self, overview: Mapping[str, Sequence[str]], source_root: Path
    ) -> None:
        for workbook_path, sheet_names in sorted(overview.items()):
            self.add_chronotopi_workbook(workbook_path, sheet_names, source_root)

    def place_family_people(self) -> None:
        """Make sure every family branch exists and holds its people."""
        for family_name in sorted(self.family_people, key=person_taxonomy_key):
            self.ensure_family_branch(family_name)
            for label in sorted(
                self.family_people[family_name], key=person_taxonomy_key
            ):
                self.ensure_person(family_name, label)

    def validate_source_branches(self) -> None:
        """Check each workbook's people sit under that workbook's surname branch.

        Validate by source-file association, not by parsing a person's label or
        assuming its surname matches the metadata record's surname.
        """
        for workbook_name, branch in self.source_family_people.items():
            branch_index = self.ensure_family_branch(branch.family_name)
            for label in branch.labels:
                person_index = self.personae_labels.get(person_taxonomy_key(label))
                if (
                    person_index is None
                    or self.occurrences[person_index].parent_index != branch_index
                ):
                    raise PersonTaxonomyError(
                        f"Person {label!r} from chronotopi source {workbook_name!r} "
                        f"is not grouped under its metadata surname branch "
                        f"{branch.family_name!r}"
                    )

    def build(self) -> PersonaeAugmentation:
        """Return the merged taxonomy and the normalized alias table."""
        occurrences = parent_first_occurrences(self.occurrences)
        personae_root_index = next(
            index
            for index, occurrence in enumerate(occurrences)
            if occurrence.parent_index is None
            and _label_key(_extract_key(occurrence.label)) == _label_key("Personae")
        )
        merged = Taxonomy(
            hierarchy=_hierarchy_from_occurrences(occurrences),
            occurrences=tuple(occurrences),
        )
        merged.validate_unique_labels()
        leaf_labels = _personae_leaf_labels(occurrences, personae_root_index)
        return PersonaeAugmentation(
            taxonomy=merged,
            aliases=_normalized_aliases(
                self.aliases, self.referenced_alias_keys, leaf_labels
            ),
        )


def augment_personae_taxonomy(
    taxonomy: Taxonomy,
    overview: Mapping[str, Sequence[str]],
    *,
    data_root: str | Path,
    synonyms_path: str | Path | None = None,
) -> PersonaeAugmentation:
    """Add metadata and chronotopi people under their metadata surname branch.

    Sheet names and metadata records can spell the same person differently, so
    people are reconciled through reviewed aliases instead of one leaf per sheet
    name. A flat leaf per name would duplicate people and drop the surname
    grouping. Each person ends up once, under the branch of the metadata record
    that owns their chronotopi workbook. The main metadata person's surname names
    that branch, relatives in the same record join it, and sheets starting with an
    underscore are skipped. The inputs are not modified, and no API call or file
    write happens here.

    Args:
        taxonomy: Parsed source taxonomy whose Personae branch is the base.
        overview: Chronotopi workbook path mapped to its sheet names.
        data_root: Folder holding the metadata workbooks named in the JSON.
        synonyms_path: Synonym JSON to use instead of the repository copy.

    Returns:
        A ``PersonaeAugmentation`` with the merged taxonomy and the aliases that
        map each source-name key to a Personae leaf label.

    Raises:
        PersonTaxonomyError: If a workbook name does not pair with a metadati
            workbook, that metadata file is missing or has no usable surname, or
            names conflict.
    """
    from metadati import read_person_record

    config = load_person_taxonomy_synonyms(synonyms_path)
    merger = _PersonaeMerger(taxonomy, config, read_person_record)
    merger.index_existing_people()
    merger.add_chronotopi_workbooks(overview, Path(data_root).resolve())
    merger.place_family_people()
    merger.validate_source_branches()
    return merger.build()
