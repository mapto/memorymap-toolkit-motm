"""Checks of the people: metadata workbooks, Personae augmentation, and placement."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping, Sequence

import openpyxl

from metadati import read_person_record
from models import MetadatiRecord
from person_taxonomy import (
    PERSON_TAXONOMY_SYNONYMS_PATH,
    PersonaeAugmentation,
    PersonTaxonomyError,
    _is_collective_label,
    _is_personae_occurrence,
    _metadata_name_variants,
    _occurrences_for,
    augment_personae_taxonomy,
    is_placeholder_name,
    metadata_workbook_name,
    person_taxonomy_alias,
    person_taxonomy_key,
)
from taxonomy import Taxonomy
from utils import clean_str
from validate import paths
from validate.report import ERROR, PERSONS, WARNING, Report
from validate.synonyms import PersonSynonyms, key_location


@dataclass(frozen=True)
class PlacementSources:
    """Source-folder inputs of the person placement check.

    ``overview`` maps each opened chronotopi workbook to its sheet names, and
    ``records`` holds the metadata records from ``read_metadata_records``.
    """

    overview: Mapping[str, Sequence[str]]
    records: Mapping[str, MetadatiRecord]


def check_person_associations(report: Report, workbooks: Sequence[Path]) -> None:
    """Check that each chronotopi workbook has its metadati workbook by name.

    The pairing is ``chronotopoi_<name>.xlsx`` with ``metadati_<name>.xlsx``.
    Augmentation stops at the first chronotopi workbook whose metadati file is
    missing, so that is an ERROR. A metadata workbook that no chronotopi workbook
    pairs with is a WARNING, because its person is not placed under Personae.
    """
    chrono_names = sorted({path.name for path in workbooks})
    metadata_files = {path.name for path in paths.SOURCE_DIR.glob("metadati*.xlsx")}
    paired: set[str] = set()
    for chrono in chrono_names:
        metadata = metadata_workbook_name(chrono)
        if metadata is None:
            report.add(
                ERROR,
                PERSONS,
                "PERSON-WORKBOOK-NAME",
                "the name does not follow chronotopoi_<name>.xlsx; augmentation stops at this workbook",
                value=chrono,
            )
        elif metadata not in metadata_files:
            report.add(
                ERROR,
                PERSONS,
                "PERSON-METADATA-MISSING",
                f"the expected {metadata} is missing from {paths.SOURCE_DIR.name}; augmentation stops at this workbook",
                value=chrono,
                hint=f"add {metadata}",
            )
        else:
            paired.add(metadata)
    for metadata in sorted(metadata_files - paired):
        report.add(
            WARNING,
            PERSONS,
            "PERSON-METADATA-UNPAIRED",
            "not paired with any chronotopi workbook; its person is not placed under Personae",
            value=metadata,
        )


def raw_birth_date(path: Path) -> str:
    """Return the Geburtsdatum text as written in the 'Scheda individuale' sheet.

    ``read_person_record`` turns this field into a date interval, and a value it
    cannot parse leaves that interval as None. The raw text lets the caller tell an
    unparseable date from a missing one. Returns an empty string when the row or
    its value is missing. A workbook without the 'Scheda individuale' sheet raises
    KeyError.
    """
    workbook = openpyxl.load_workbook(path, read_only=True, data_only=True)
    try:
        for row in workbook["Scheda individuale"].iter_rows(values_only=True):
            if row and clean_str(row[0]) == "Geburtsdatum":
                return clean_str(row[1]) if len(row) > 1 else ""
        return ""
    finally:
        workbook.close()


def read_metadata_records(report: Report) -> dict[str, MetadatiRecord]:
    """Read each metadati workbook in the source folder, reporting unreadable ones.

    Only the top level of the source folder is searched, which matches what the
    augmentation reads. The result is keyed by file name. A workbook that
    ``read_person_record`` cannot parse is an ERROR and is left out.
    """
    records: dict[str, MetadatiRecord] = {}
    for path in sorted(paths.SOURCE_DIR.glob("metadati*.xlsx")):
        try:
            records[path.name] = read_person_record(path)
        except Exception as exc:
            report.add(
                ERROR,
                PERSONS,
                "PERSON-METADATA-UNREADABLE",
                f"metadata cannot be read ({exc})",
                value=path.name,
                where=paths.display(path),
            )
    report.stats.metadata_records = len(records)
    return records


def check_metadata_records(
    report: Report, records: Mapping[str, MetadatiRecord]
) -> None:
    """Check each metadata record's identifier, main name, and birth date.

    A record without a metadata identifier (Metadaten ID) is a WARNING, and so is
    a main name that is missing or a placeholder. A birth date that the parser
    cannot read is a WARNING that shows the raw text, and the date is then not
    compared with chronotopi dates. Two records with the same identifier are an
    ERROR, because the import looks up people by this identifier.
    """
    owners: defaultdict[str, list[str]] = defaultdict(list)
    for file_name, record in records.items():
        person = record.person
        identifier = clean_str(record.identifier)
        if identifier:
            owners[identifier].append(file_name)
        else:
            report.add(
                WARNING,
                PERSONS,
                "PERSON-NO-IDENTIFIER",
                "no metadata identifier (Metadaten ID) found",
                value=file_name,
            )
        given = person.get("given_name")
        family = person.get("family_name")
        if is_placeholder_name(given) or is_placeholder_name(family):
            report.add(
                WARNING,
                PERSONS,
                "PERSON-NAME-MISSING",
                "the main name is missing or a placeholder",
                value=f"given {clean_str(given)!r}, family {clean_str(family)!r}",
                where=file_name,
            )
        if person.get("birth_date_interval") is None:
            raw = raw_birth_date(paths.SOURCE_DIR / file_name)
            if raw:
                report.add(
                    WARNING,
                    PERSONS,
                    "PERSON-BIRTH-DATE-UNPARSED",
                    "the birth date cannot be parsed; it is not compared with chronotopi",
                    value=raw,
                    where=f"{file_name} [Scheda individuale] Geburtsdatum",
                )
    for identifier, files in owners.items():
        if len(files) > 1:
            report.add(
                ERROR,
                PERSONS,
                "PERSON-IDENTIFIER-SHARED",
                "the identifier is used by several metadata workbooks; the import looks up people by it",
                value=identifier,
                uses=sorted(files),
            )


def augment_dry_run(
    report: Report, taxonomy: Taxonomy, overview: Mapping[str, Sequence[str]]
) -> PersonaeAugmentation | None:
    """Run the Personae augmentation in memory and report a failure as an ERROR.

    The augmentation reads the associated metadata workbooks and merges their
    people under each surname branch. It writes nothing. A missing association, a
    conflict between person names, or a metadata record without a usable surname
    raises an error, which is reported here. Returns None in that case, and
    ``run_checks`` then skips the dry-run import and the placement checks.
    """
    try:
        return augment_personae_taxonomy(taxonomy, overview, data_root=paths.SOURCE_DIR)
    except (PersonTaxonomyError, OSError, KeyError, ValueError) as exc:
        report.add(
            ERROR,
            PERSONS,
            "PERSON-AUGMENT-FAILED",
            f"augmentation failed: {exc}",
            where=paths.display(paths.SOURCE_DIR),
        )
        return None


def check_person_placement(
    report: Report,
    sources: PlacementSources,
    taxonomy: Taxonomy,
    synonyms: PersonSynonyms,
    person_aliases: Mapping[str, str],
) -> None:
    """Find aliases the augmentation silently drops and sheets that become raw leaves.

    The augmentation drops an alias whose target is not a Personae leaf and that no
    sheet uses, so each such alias is a WARNING. A chronotopi sheet that matches no
    metadata name, MAXQDA person, or alias becomes a raw Personae leaf, which is
    also a WARNING. Sheets whose names start with an underscore are skipped, as in
    the notebook.
    """
    name = PERSON_TAXONOMY_SYNONYMS_PATH
    for pair in synonyms.aliases:
        if person_taxonomy_key(pair.source) not in person_aliases:
            report.add(
                WARNING,
                PERSONS,
                "PERSON-ALIAS-IGNORED",
                f"the alias to {pair.target!r} is ignored; its target is not a Personae leaf and no sheet uses it",
                value=pair.source,
                where=key_location(name, "aliases", pair.source),
            )
    occurrences = _occurrences_for(taxonomy)
    parent_indexes = {
        occurrence.parent_index
        for occurrence in occurrences
        if occurrence.parent_index is not None
    }
    known = {
        person_taxonomy_key(occurrence.label)
        for index, occurrence in enumerate(occurrences)
        if _is_personae_occurrence(occurrence)
        and index not in parent_indexes
        and not _is_collective_label(occurrence.label)
    }
    for record in sources.records.values():
        for variant in _metadata_name_variants(record.person):
            known.add(person_taxonomy_key(variant))
    for pair in synonyms.aliases:
        known.add(person_taxonomy_key(pair.source))
        known.add(person_taxonomy_key(pair.target))
    for path_text, sheets in sources.overview.items():
        workbook = Path(path_text).name
        for sheet in sheets:
            if sheet.startswith("_"):
                continue
            if (
                person_taxonomy_key(sheet) in known
                or person_taxonomy_alias(sheet) is not None
            ):
                continue
            report.add(
                WARNING,
                PERSONS,
                "PERSON-RAW-LEAF",
                "no metadata record, MAXQDA person, or alias matches; the sheet becomes a raw Personae leaf",
                value=sheet,
                where=f"{workbook} [{sheet}]",
                hint="add an alias in person_taxonomy_synonyms.json or fix the sheet name",
            )
