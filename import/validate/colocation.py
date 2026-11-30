"""Classify the location names of the chronotopi events by how the import places them.

Each event has an end location, built from ``place_name`` and ``place_detail``,
and optionally a start location, the previous place of the same sheet. The import
links each name to the GO part of the taxonomy in one of three ways:

- directly, through an exact GO label or a reviewed alias;
- as a supplemental concept, created under its reviewed parent hint;
- not at all, when the name is a reviewed exclusion such as Koblenz.

A name that is none of these cannot be placed. ``validate.places`` reports it as
an ERROR, and the event would be imported without a place in the taxonomy. This
module only collects the names and classifies them; it adds no findings.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from typing import Any, Iterable, Mapping, Sequence

from events import prepare_event_data
from taxonomy import TaxonomyError
from taxonomy_import import TaxonomyImport, without_uncertainty
from utils import clean_str
from validate.report import (
    OUTCOME_DIRECT,
    OUTCOME_FAILED,
    OUTCOME_SUPPLEMENTAL,
    OUTCOME_UNMAPPED,
)
from validate.rows import cell, location_of, use_of

__all__ = [
    "OUTCOME_DIRECT",
    "OUTCOME_FAILED",
    "OUTCOME_SUPPLEMENTAL",
    "OUTCOME_UNMAPPED",
    "EventUsage",
    "Placement",
    "classify_locations",
    "collect_events",
    "event_locations",
]


@dataclass(frozen=True)
class Placement:
    """How one location name is placed in the taxonomy.

    ``outcome`` is one of the ``OUTCOME_*`` constants. ``detail`` holds the
    reason when the name cannot be placed, and is empty otherwise.
    """

    outcome: str
    detail: str = ""


@dataclass(frozen=True)
class EventUsage:
    """The location names of the event rows and the event counts.

    ``usage`` maps each name to the cells that use it, ``prepared`` counts the rows
    that create an event, and ``skipped`` counts the rows that have an event label
    or a place name but do not create an event.
    """

    usage: dict[str, list[str]]
    prepared: int
    skipped: int


def classify_locations(
    importer: TaxonomyImport, names: Iterable[str]
) -> dict[str, Placement]:
    """Return how each name is placed in the taxonomy, without raising.

    The dry-run resolver ``ensure_location_concept`` creates a supplemental node
    for a parent hint, and a later exact lookup of that hint then finds it. To keep
    the outcome independent of the order of the names, every exact lookup is made
    before the first ``ensure_location_concept`` call. A name with an exact GO
    label or reviewed alias is direct. Otherwise ``ensure_location_concept`` gives
    a supplemental node, None for a reviewed exclusion (unmapped), or raises
    ``TaxonomyError`` for a name it cannot place (failed).
    """
    ordered = sorted(set(names), key=str.casefold)
    direct = {
        name for name in ordered if importer.resolve_location_exact(name) is not None
    }
    placements: dict[str, Placement] = {}
    for name in ordered:
        if name in direct:
            placements[name] = Placement(OUTCOME_DIRECT)
            continue
        try:
            concept_id = importer.ensure_location_concept(name)
        except TaxonomyError as exc:
            placements[name] = Placement(OUTCOME_FAILED, str(exc))
            continue
        outcome = OUTCOME_UNMAPPED if concept_id is None else OUTCOME_SUPPLEMENTAL
        placements[name] = Placement(outcome)
    return placements


def collect_events(rows: Sequence[Mapping[Any, Any]]) -> EventUsage:
    """Map each location name that an event needs to the cells that use it.

    The end location is the name built by ``prepare_event_data``, which includes
    any place detail. The start location is the ``start_location`` cell, and it
    counts only when it differs from the end location, as in
    ``create_event_locations``. Rows that do not create an event are skipped, as
    the import skips them, and counted when they hold an event label or a place
    name. Blank spreadsheet rows are not counted.

    A trailing question mark marks uncertainty only, so names are keyed without
    it, as ``without_uncertainty`` does. ``Genua?`` and ``Genua`` therefore form
    one location, and each is reported once.
    """
    usage: dict[str, list[str]] = defaultdict(list)
    prepared = 0
    skipped = 0
    for row in rows:
        event = prepare_event_data(row)
        if event is None:
            skipped += bool(cell(row, "event_label") or cell(row, "place_name"))
            continue
        prepared += 1
        end = without_uncertainty(event.location_name)
        usage[end].append(use_of(row, "place_name"))
        start = without_uncertainty(clean_str(row.get("start_location", "")))
        if start and start != end:
            usage[start].append(f"{location_of(row)}, start location (previous place)")
    return EventUsage(dict(usage), prepared, skipped)


def event_locations(rows: Sequence[Mapping[Any, Any]]) -> dict[str, list[str]]:
    """Return only the name-to-cells map of ``collect_events``."""
    return collect_events(rows).usage
