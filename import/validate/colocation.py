"""Check that every location of a chronotopi event can be colocated in the taxonomy.

Each event has an end location, built from ``place_name`` and ``place_detail``,
and optionally a start location, the previous place of the same sheet. The import
links each name to the GO part of the taxonomy in one of three ways:

- directly, through an exact GO label or a reviewed alias;
- as a supplemental concept, created under its reviewed parent hint;
- not at all, when the name is a reviewed exclusion such as Koblenz.

A name that is none of these cannot be colocated. It is reported as an ERROR, and
the event would be imported without a place in the taxonomy. Names that the
synonyms JSON already addresses, through a reviewed parent hint or a reviewed
exclusion, are not reported.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from typing import Any, Mapping, Sequence

from events import prepare_event_data
from taxonomy import TaxonomyError
from taxonomy_import import TaxonomyImport, without_uncertainty
from utils import clean_str
from validate.report import ERROR, INFO, PLACES, Report
from validate.rows import location_of

OUTCOME_DIRECT = "direct"
OUTCOME_SUPPLEMENTAL = "supplemental"
OUTCOME_UNMAPPED = "unmapped"
OUTCOME_FAILED = "failed"
SHOWN_USES = 2


@dataclass(frozen=True)
class Placement:
    """How one location name is placed in the taxonomy.

    ``outcome`` is one of the ``OUTCOME_*`` constants. ``detail`` holds the
    reason when the name cannot be placed, and is empty otherwise.
    """

    outcome: str
    detail: str = ""


def place_location(importer: TaxonomyImport, name: str) -> Placement:
    """Return how ``name`` is placed in the taxonomy, without raising.

    An exact GO label or reviewed alias is tried first. Otherwise the dry-run
    resolver ``ensure_location_concept`` is used, which creates a supplemental
    node under the parent hint. It returns None for a reviewed exclusion, and
    raises ``TaxonomyError`` for a name it cannot place, which is reported as
    ``OUTCOME_FAILED``.
    """
    if importer.resolve_location_exact(name) is not None:
        return Placement(OUTCOME_DIRECT)
    try:
        concept_id = importer.ensure_location_concept(name)
    except TaxonomyError as exc:
        return Placement(OUTCOME_FAILED, str(exc))
    if concept_id is None:
        return Placement(OUTCOME_UNMAPPED)
    return Placement(OUTCOME_SUPPLEMENTAL)


def event_locations(rows: Sequence[Mapping[Any, Any]]) -> dict[str, list[str]]:
    """Map each location name that an event needs to the rows that use it.

    The end location is the name built by ``prepare_event_data``, which includes
    any place detail. The start location is the ``start_location`` cell, and it
    counts only when it differs from the end location, as in
    ``create_event_locations``. Rows that do not create an event are skipped, as
    the import skips them. Each use is described with ``location_of``.

    A trailing question mark marks uncertainty only, so names are keyed without
    it, as ``without_uncertainty`` does. ``Genua?`` and ``Genua`` therefore form
    one location, and each is reported once.
    """
    usage: dict[str, list[str]] = defaultdict(list)
    for row in rows:
        event = prepare_event_data(row)
        if event is None:
            continue
        where = location_of(row)
        end = without_uncertainty(event.location_name)
        usage[end].append(where)
        start = without_uncertainty(clean_str(row.get("start_location", "")))
        if start and start != end:
            usage[start].append(where)
    return dict(usage)


def describe_uses(uses: Sequence[str]) -> str:
    """Return the first uses of a location and how many more there are."""
    shown = "; ".join(uses[:SHOWN_USES])
    hidden = len(uses) - SHOWN_USES
    return shown + (f" and {hidden} more" if hidden > 0 else "")


def check_locations(
    report: Report, importer: TaxonomyImport, usage: Mapping[str, Sequence[str]]
) -> None:
    """Place every location name and report the ones that cannot be colocated.

    Only a failed name is reported, as an ERROR that names its first uses. A name
    that resolves to a GO label, becomes a supplemental concept under its reviewed
    parent hint, or is a reviewed exclusion is addressed by the synonyms JSON and
    is not listed. One INFO line gives the counts per outcome.
    """
    outcomes: Counter[str] = Counter()
    for name in sorted(usage, key=str.casefold):
        placement = place_location(importer, name)
        outcomes[placement.outcome] += 1
        if placement.outcome == OUTCOME_FAILED:
            report.add(
                ERROR,
                PLACES,
                f"Cannot be colocated in taxonomy: {placement.detail}; "
                f"used at {describe_uses(usage[name])}",
            )
    report.add(
        INFO,
        PLACES,
        f"{len(usage)} distinct locations: {outcomes[OUTCOME_DIRECT]} direct, "
        f"{outcomes[OUTCOME_SUPPLEMENTAL]} supplemental, "
        f"{outcomes[OUTCOME_UNMAPPED]} reviewed as unmapped, "
        f"{outcomes[OUTCOME_FAILED]} cannot be colocated",
    )


def check_colocation(
    report: Report, importer: TaxonomyImport | None, rows: Sequence[Mapping[Any, Any]]
) -> None:
    """Check the locations of all event rows with the dry-run importer.

    Without an importer the locations cannot be checked, which is reported as an
    ERROR, so a run that skipped the check does not look clean.
    """
    if importer is None:
        report.add(
            ERROR,
            PLACES,
            "location colocation checks skipped: the dry-run taxonomy import did not complete",
        )
        return
    check_locations(report, importer, event_locations(rows))
