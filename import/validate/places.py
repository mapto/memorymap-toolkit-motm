"""Checks of the place names: the reviewed maps and the linking of every name.

``check_location_graph`` checks the reviewed alias and parent maps. ``check_places``
dry-runs the linking of every place name that events use or that the location
rebuild reads, with one classifier from ``validate.colocation``.
"""

from __future__ import annotations

from typing import Any, Iterable, Mapping, Sequence

from locations import LOCATION_TAXONOMY_SYNONYMS_PATH, taxonomy_label_key
from rebuild_locations import (
    read_chronotopi_sources,
    read_existing_workbook,
    read_metadata_sources,
)
from taxonomy import TaxonomyError
from taxonomy_import import TaxonomyImport, without_uncertainty
from utils import clean_str
from validate import paths
from validate.colocation import OUTCOME_FAILED, classify_locations, collect_events
from validate.report import ERROR, PLACES, WARNING, Report
from validate.synonyms import LocationSynonyms, SynonymPair, key_location

SYNONYMS_PATH = LOCATION_TAXONOMY_SYNONYMS_PATH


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


def _entry_locations(synonyms: LocationSynonyms, keys: Iterable[str]) -> list[str]:
    """Return the JSON locations of the alias and parent entries with these keys."""
    wanted = set(keys)
    return [
        key_location(SYNONYMS_PATH, section, pair.source)
        for section, pairs in (
            ("aliases", synonyms.aliases),
            ("canonical_parents", synonyms.parents),
        )
        for pair in pairs
        if taxonomy_label_key(pair.source) in wanted
    ]


def _check_alias_chains(
    report: Report, synonyms: LocationSynonyms, go_keys: set[str]
) -> None:
    """Warn about an alias whose target is another alias and not a GO label."""
    aliases = synonyms.alias_map()
    for pair in synonyms.aliases:
        source = taxonomy_label_key(pair.source)
        target = taxonomy_label_key(pair.target)
        if target != source and target in aliases and target not in go_keys:
            report.add(
                WARNING,
                PLACES,
                "PLACE-ALIAS-CHAIN",
                f"the target {pair.target!r} is itself an alias and not a GO label, "
                "and lookups stop after one step",
                value=pair.source,
                where=key_location(SYNONYMS_PATH, "aliases", pair.source),
                hint=f"point it at {aliases[target]!r} directly",
            )


def _check_parent_cycles(report: Report, synonyms: LocationSynonyms) -> None:
    """Report each cycle in the canonical parent map as an ERROR."""
    originals = {taxonomy_label_key(pair.source): pair.source for pair in synonyms.parents}
    for cycle in parent_cycles(synonyms.parent_map()):
        report.add(
            ERROR,
            PLACES,
            "PLACE-PARENT-CYCLE",
            "canonical_parents form a cycle; the import raises when it reaches one",
            value=" -> ".join(cycle),
            uses=[
                key_location(SYNONYMS_PATH, "canonical_parents", originals.get(key, key))
                for key in cycle[:-1]
            ],
        )


def _check_shadowed_entries(report: Report, synonyms: LocationSynonyms) -> None:
    """Warn about alias or parent entries that a reviewed exclusion makes unused.

    A reviewed_unmapped term wins over an alias or parent entry with the same key.
    An excluded_contains term matches by substring, so any entry whose key
    contains it is shadowed in the same way.
    """
    keys = set(synonyms.alias_map()) | set(synonyms.parent_map())
    seen: set[str] = set()
    for term in synonyms.reviewed:
        key = taxonomy_label_key(term)
        if key in keys and key not in seen:
            seen.add(key)
            report.add(
                WARNING,
                PLACES,
                "PLACE-REVIEWED-SHADOWS-ENTRY",
                "the reviewed exclusion wins, so the alias or parent entry is never used",
                value=term,
                where=key_location(SYNONYMS_PATH, "reviewed_unmapped", term),
                uses=_entry_locations(synonyms, [key]),
            )
    seen.clear()
    for term in synonyms.excluded:
        key = taxonomy_label_key(term)
        hits = sorted(entry for entry in keys if key and key in entry)
        if hits and key not in seen:
            seen.add(key)
            report.add(
                WARNING,
                PLACES,
                "PLACE-EXCLUDED-SHADOWS-ENTRY",
                "excluded_contains matches these alias or parent entries, so they are never used",
                value=term,
                where=key_location(SYNONYMS_PATH, "excluded_contains", term),
                uses=_entry_locations(synonyms, hits),
            )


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
    _check_alias_chains(report, synonyms, go_keys)
    _check_parent_cycles(report, synonyms)
    _check_shadowed_entries(report, synonyms)


def _rebuild_names() -> dict[str, list[str]]:
    """Map each place name that the location rebuild and sync read to its source.

    The sources carry no row positions, so the uses name the kind of source: the
    chronotopi workbooks and the metadati workbooks that the rebuild reads under
    data/, and the rows of locations.xlsx. Names are keyed without a trailing
    uncertainty mark, as in ``collect_events``. Blank names are left out.
    """
    sources = {
        "location rebuild: chronotopi workbooks under data/": [
            source.name for source in read_chronotopi_sources(paths.DATA_DIR).values()
        ],
        "location rebuild: metadati workbooks under data/": [
            source.name for source in read_metadata_sources(paths.DATA_DIR).values()
        ],
    }
    if paths.LOCATION_WORKBOOK.is_file():
        _, records = read_existing_workbook(paths.LOCATION_WORKBOOK)
        sources[f"{paths.LOCATION_WORKBOOK.name}, location column"] = [
            clean_str(record.get("location")) for record in records.values()
        ]
    names: dict[str, list[str]] = {}
    for label, found in sources.items():
        for name in found:
            key = without_uncertainty(name)
            if key and label not in names.setdefault(key, []):
                names[key].append(label)
    return names


def _check_parent_hints(
    report: Report, importer: TaxonomyImport, parents: Sequence[SynonymPair]
) -> None:
    """Dry-run the linking of each parent hint and report the ones that fail."""
    for pair in parents:
        try:
            importer.ensure_location_concept(pair.target)
        except TaxonomyError as exc:
            report.add(
                ERROR,
                PLACES,
                "PLACE-PARENT-HINT-UNRESOLVED",
                f"the parent hint cannot be linked: {exc}",
                value=pair.target,
                where=key_location(SYNONYMS_PATH, "canonical_parents", pair.source),
            )


def check_places(
    report: Report,
    importer: TaxonomyImport | None,
    synonyms: LocationSynonyms | None,
    rows: Sequence[Mapping[Any, Any]],
) -> None:
    """Dry-run the linking of every place name that events or the rebuild use.

    The names are the locations of the event rows (end and start, as the import
    creates them), and the names that the location rebuild reads under data/ and
    from locations.xlsx. One classifier places each name: ``direct`` through an
    exact GO label or alias, ``supplemental`` under a parent hint, ``unmapped`` for
    a reviewed exclusion, or ``failed``. A failed name is an ERROR that lists every
    cell that uses it; a name that only the rebuild reads cites its source. The
    counts go to the statistics. Parent hints from the synonym file are dry-run
    too. Without a dry-run importer, the check is an ERROR, so a run that skipped it
    does not look clean.
    """
    events = collect_events(rows)
    report.stats.events_prepared = events.prepared
    report.stats.events_skipped = events.skipped
    if importer is None:
        report.add(
            ERROR,
            PLACES,
            "PLACE-SKIPPED",
            "place checks skipped: the dry-run taxonomy import did not complete",
        )
        return
    names = {**_rebuild_names(), **events.usage}
    for name, placement in classify_locations(importer, names).items():
        report.stats.locations[placement.outcome] += 1
        if placement.outcome == OUTCOME_FAILED:
            report.add(
                ERROR,
                PLACES,
                "PLACE-UNRESOLVED",
                f"cannot be placed in the taxonomy: {placement.detail}",
                value=name,
                uses=names[name],
                hint="add an alias, a canonical parent, or a reviewed exclusion in "
                f"{SYNONYMS_PATH.name}",
            )
    if synonyms is not None:
        _check_parent_hints(report, importer, synonyms.parents)
