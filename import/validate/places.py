"""Checks of the place names that the location rebuild and the notebook link.

``check_location_graph`` checks the reviewed alias and parent maps, and
``check_places`` dry-runs the linking of every place name that the rebuild reads.
``validate.colocation`` checks the names that events use.
"""

from __future__ import annotations

from typing import Mapping, Sequence

from locations import (
    LOCATION_TAXONOMY_SYNONYMS_PATH,
    taxonomy_label_key,
    taxonomy_match_excluded,
)
from rebuild_locations import (
    read_chronotopi_sources,
    read_existing_workbook,
    read_metadata_sources,
)
from taxonomy import TaxonomyError
from taxonomy_import import TaxonomyImport
from utils import clean_str
from validate import paths
from validate.report import ERROR, INFO, PLACES, WARNING, Report
from validate.synonyms import LocationSynonyms, SynonymPair


def parent_cycles(parents: Mapping[str, str]) -> list[list[str]]:
    """Return each distinct cycle in the normalized parent map once.

    Each child is followed up its parent chain until the chain ends or a node
    repeats. A repeated node closes a cycle, and cycles with the same members are
    returned once, however many children lead into them. The import raises when it
    reaches a location in a cycle, so ``check_location_graph`` reports each one as
    an ERROR.
    """
    cycles: list[list[str]] = []
    seen: set[frozenset[str]] = set()
    for start in parents:
        path: list[str] = []
        node: str | None = start
        while node is not None and node in parents and node not in path:
            path.append(node)
            node = taxonomy_label_key(parents[node])
        if node is not None and node in path:
            cycle = path[path.index(node) :]
            signature = frozenset(cycle)
            if signature not in seen:
                seen.add(signature)
                cycles.append([*cycle, node])
    return cycles


def check_location_graph(
    report: Report, synonyms: LocationSynonyms, go_keys: set[str]
) -> None:
    """Check the normalized alias and parent maps for chains, cycles, and overlaps.

    ``go_keys`` holds the normalized GO labels. Lookups stop after one alias step,
    so an alias whose target is another alias, and not a GO label, is a WARNING. A
    cycle in the parent map is an ERROR. A reviewed exclusion that also has an
    alias or parent entry is a WARNING, because the exclusion wins and the entry is
    never used. An ``excluded_contains`` term matches by substring, so any entry
    whose key contains it gets the same WARNING.
    """
    name = LOCATION_TAXONOMY_SYNONYMS_PATH.name
    aliases = synonyms.alias_map()
    parents = synonyms.parent_map()
    keys = set(aliases) | set(parents)
    for source, target in aliases.items():
        target_key = taxonomy_label_key(target)
        if target_key != source and target_key in aliases and target_key not in go_keys:
            report.add(
                WARNING,
                PLACES,
                f"{name}: alias {source!r} -> {target!r}: the target is itself an alias and not a "
                "GO label, and lookups stop after one step",
            )
    for cycle in parent_cycles(parents):
        report.add(
            ERROR, PLACES, f"{name}: canonical_parents cycle {' -> '.join(cycle)}"
        )
    for term in sorted({taxonomy_label_key(term) for term in synonyms.reviewed}):
        if term in keys:
            report.add(
                WARNING,
                PLACES,
                f"{name}: reviewed_unmapped {term!r} also has an alias or parent entry; "
                "the exclusion wins and that entry is never used",
            )
    for term in sorted({taxonomy_label_key(term) for term in synonyms.excluded}):
        hits = sorted(key for key in keys if term and term in key)
        if hits:
            report.add(
                WARNING,
                PLACES,
                f"{name}: excluded_contains {term!r} matches {hits[:5]}; those alias or parent entries are never used",
            )


def _place_names() -> set[str]:
    """Collect the place names that the location rebuild and sync read, without blanks."""
    names = {source.name for source in read_chronotopi_sources(paths.DATA_DIR).values()}
    names.update(
        source.name for source in read_metadata_sources(paths.DATA_DIR).values()
    )
    if paths.LOCATION_WORKBOOK.is_file():
        _, records = read_existing_workbook(paths.LOCATION_WORKBOOK)
        names.update(clean_str(record.get("location")) for record in records.values())
    names.discard("")
    return names


def _link_place(report: Report, importer: TaxonomyImport, name: str) -> bool:
    """Dry-run the linking of one place name and return True for a supplemental name.

    A name with no direct GO label or alias becomes a supplemental concept, so
    True is returned. A name that cannot be linked is an ERROR, and False is
    returned so that it is not listed as supplemental.
    """
    direct = importer.resolve_location_exact(name) is not None
    try:
        importer.ensure_location_concept(name)
    except TaxonomyError as exc:
        report.add(ERROR, PLACES, f"place {name!r} cannot be linked: {exc}")
        return False
    return not direct


def _check_parent_hints(
    report: Report, importer: TaxonomyImport, parents: Sequence[SynonymPair]
) -> None:
    """Dry-run the linking of each parent hint and report the ones that fail."""
    for pair in parents:
        try:
            importer.ensure_location_concept(pair.target)
        except TaxonomyError as exc:
            report.add(
                ERROR, PLACES, f"parent hint {pair.target!r} cannot be linked: {exc}"
            )


def _report_place_lists(
    report: Report, excluded: list[str], supplemental: list[str]
) -> None:
    """Add one INFO line for the reviewed-unmapped names and one for the supplemental names."""
    if excluded:
        report.add(
            INFO,
            PLACES,
            f"{len(excluded)} place names are reviewed as unmapped: "
            f"{', '.join(sorted(excluded, key=str.casefold))}",
        )
    if supplemental:
        report.add(
            INFO,
            PLACES,
            f"{len(supplemental)} place names have no direct GO label or alias and become "
            f"supplemental concepts: {', '.join(sorted(supplemental, key=str.casefold))}",
        )


def check_places(
    report: Report, importer: TaxonomyImport | None, synonyms: LocationSynonyms | None
) -> None:
    """Dry-run the location linking for every name the rebuild and sync would see.

    Names come from the chronotopi and metadata workbooks that the location
    rebuild reads under data/, and from the rows of locations.xlsx. Each name is
    passed to ``ensure_location_concept``, the resolver that the notebook's
    location sync uses. A name excluded as reviewed-unmapped is listed in one INFO
    line, a name with no direct GO label is listed as a new supplemental concept,
    also in INFO, and a name that cannot be linked is an ERROR. Parent hints from
    the synonym file are dry-run too. Without a dry-run importer, the check is
    skipped with one INFO line.
    """
    if importer is None:
        report.add(
            INFO,
            PLACES,
            "place checks skipped: the dry-run taxonomy import did not complete",
        )
        return
    excluded: list[str] = []
    supplemental: list[str] = []
    for name in sorted(_place_names(), key=str.casefold):
        if taxonomy_match_excluded(name):
            excluded.append(name)
        elif _link_place(report, importer, name):
            supplemental.append(name)
    if synonyms is not None:
        _check_parent_hints(report, importer, synonyms.parents)
    _report_place_lists(report, excluded, supplemental)
