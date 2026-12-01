"""Command line entry point: run every check and print the report."""

from __future__ import annotations

import argparse
from typing import Any, Sequence

from models import MetadatiRecord
from taxonomy_import import TaxonomyImport
from validate.biographies import check_biographies
from validate.family import augment_family_dry_run, check_family_relations
from validate.fields import check_fields
from validate.files import check_files, check_headers, check_rebuild_scope
from validate.persons import (
    PlacementSources,
    augment_dry_run,
    check_metadata_records,
    check_person_associations,
    check_person_placement,
    read_metadata_records,
)
from validate.places import check_location_graph, check_places
from validate.report import DEFAULT_LIMIT, ERROR, Report
from validate.sheets import ChronotopiData, check_rows, check_sheets, load_chronotopi
from validate.synonym_readers import read_location_synonyms, read_person_synonyms
from validate.synonyms import PersonSynonyms
from validate.taxonomy_checks import (
    LoadedTaxonomy,
    check_taxonomy_copies,
    dry_run_import,
    load_maxqda,
)
from validate.values import check_values


def finish(report: Report, show_all: bool) -> int:
    print(report.render(None if show_all else DEFAULT_LIMIT))
    return 1 if report.count(ERROR) else 0


def dry_run_taxonomy(
    report: Report,
    loaded: LoadedTaxonomy,
    chrono: ChronotopiData,
    records: dict[str, MetadatiRecord],
    person: PersonSynonyms | None,
) -> TaxonomyImport | None:
    """Augment the taxonomy with the people, dry-run its import, and check placement.

    Without readable person synonyms there is nothing to augment with, so None
    is returned. The importer is also None after an ERROR when the augmentation
    or the dry-run import fails. The person placement check runs whenever the
    augmentation succeeds.
    """
    if person is None:
        return None
    family = augment_family_dry_run(report, loaded.taxonomy)
    check_family_relations(report, family, records)
    base = family.taxonomy if family else loaded.taxonomy
    augmentation = augment_dry_run(report, base, chrono.overview)
    if augmentation is None:
        return None
    importer = dry_run_import(
        report, augmentation.taxonomy, augmentation.aliases, family
    )
    sources = PlacementSources(chrono.overview, records)
    check_person_placement(
        report, sources, loaded.taxonomy, person, augmentation.aliases
    )
    return importer


def check_chronotopi(
    report: Report,
    chrono: ChronotopiData,
    rows: list[dict[Any, Any]],
    importer: TaxonomyImport | None,
    labels: dict[str, str],
) -> None:
    """Run the checks that read the chronotopi table: sheets, rows, values, biographies."""
    check_sheets(report, chrono, importer)
    check_rows(report, rows)
    check_fields(report, rows)
    check_values(report, rows, list(chrono.frame.columns), importer, labels)
    check_biographies(report, chrono)


def run_checks(report: Report) -> None:
    """Run every check in order and add the findings to ``report``.

    The MAXQDA taxonomy is loaded before the checks that need it. If it cannot be
    loaded, the run stops after the first four checks and reports that. Nothing is
    written.
    """
    workbooks = check_files(report)
    report.stats.workbooks = len(workbooks)
    check_headers(report)
    check_rebuild_scope(report)
    check_taxonomy_copies(report)

    loaded = load_maxqda(report)
    if loaded is None:
        return
    location = read_location_synonyms(report)
    person = read_person_synonyms(report)
    if location is not None:
        check_location_graph(report, location, loaded.go_keys)
    check_person_associations(report, workbooks)

    chrono = load_chronotopi(report, workbooks)
    records = read_metadata_records(report)
    check_metadata_records(report, records)

    importer = dry_run_taxonomy(report, loaded, chrono, records, person)
    rows = chrono.frame.to_dict("records")
    check_places(report, importer, location, rows)
    check_chronotopi(report, chrono, rows, importer, loaded.labels)


def main(argv: Sequence[str] | None = None) -> int:
    """Run every check, print the findings report, and return the exit status.

    ``--all`` prints every finding instead of capping each list. ``argv`` defaults
    to ``sys.argv[1:]``. Returns 1 when the report has at least one ERROR, and 0
    otherwise.
    """
    parser = argparse.ArgumentParser(
        prog="validate",
        description="Report data inconsistencies without changing anything.",
    )
    parser.add_argument(
        "--all",
        action="store_true",
        help="print every finding instead of capping each list",
    )
    args = parser.parse_args(argv)

    report = Report()
    run_checks(report)
    return finish(report, args.all)
