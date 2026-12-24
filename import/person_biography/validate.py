"""Checking existing API records against planned biographies.

This is the validate step, between the plan and the apply step. It is read-only.
It fetches Person, timespan, and location records and raises
``PersonBiographyConflictError`` when a planned birth or death date or place
disagrees with a stored value. The notebook calls it after ``login()`` and before
any taxonomy, location, or Person write, so a clash is reported before anything
changes. Persons are matched by identity key, using the default person synonyms
file. ``get_person_id`` in the apply step can match a Person by a looser name, so
a Person found only by that route is not checked here.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from api_client import api_get
from person_biography.identity import _people_by_identity
from person_biography.model import PersonBiography, PersonBiographyConflictError
from person_biography.places import _location_name, place_names_equivalent
from person_biography.plan import _plan_values
from person_biography.spans import _span_intersection, _span_label, _stored_date_span
from person_taxonomy import load_person_taxonomy_synonyms


def _as_object_list(value: object) -> list[Any]:
    """Return an API response as a list of records.

    ``api_get`` returns a list for a collection and a dict for a single object, and
    it can return other JSON values. A dict becomes a one-item list, and any other
    non-list value becomes an empty list. Callers can then loop without checking
    the shape first.
    """
    if isinstance(value, list):
        return value
    if isinstance(value, Mapping):
        return [value]
    return []


def _timespan_conflicts(
    biography: PersonBiography,
    person: Mapping[str, Any],
    timespans: Mapping[str, Mapping[str, Any]],
) -> list[str]:
    """Return the date conflicts between one planned biography and one Person.

    The stored lifespan is taken from ``timespans``, a map of listed timespans by
    ID. It is fetched with ``api_get`` only when the listing lacks it. A stored
    date with no overlap with the planned span is a conflict.
    """
    timespan_id = person.get("lifespan")
    if not timespan_id:
        return []
    timespan = timespans.get(str(timespan_id))
    if timespan is None:
        timespan = api_get(f"timespans/{timespan_id}")
    if not isinstance(timespan, Mapping):
        return []

    conflicts = []
    for kind in ("birth", "death"):
        incoming = getattr(biography, f"{kind}_span")
        existing_value = timespan.get("start" if kind == "birth" else "end")
        metadata_span = getattr(biography, f"metadata_{kind}_span")
        existing_span = _stored_date_span(existing_value, metadata_span)
        if (
            incoming
            and existing_span
            and _span_intersection(incoming, existing_span) is None
        ):
            conflicts.append(
                f"Existing Person {person['id']} {kind} date "
                f"{_span_label(existing_span)} conflicts with "
                f"planned value {_span_label(incoming)} for "
                f"{biography.person_name!r}"
            )
    return conflicts


def _place_conflicts(
    biography: PersonBiography,
    person: Mapping[str, Any],
    location_cache: dict[str, str | None],
) -> list[str]:
    """Return the place conflicts between one planned biography and one Person.

    A planned place is compared with the stored location name, and only when both
    exist. A place that is not equivalent under ``place_names_equivalent`` is a
    conflict. ``location_cache`` is shared across Persons, so each location is read
    once.
    """
    conflicts = []
    for kind in ("birth", "death"):
        incoming_place = getattr(biography, f"{kind}_place")
        existing_id = person.get(f"{kind}_place")
        if not incoming_place or not existing_id:
            continue
        existing_place = _location_name(existing_id, location_cache)
        if existing_place and not place_names_equivalent(
            incoming_place, existing_place
        ):
            conflicts.append(
                f"Existing Person {person['id']} {kind} place "
                f"{existing_place!r} conflicts with planned value "
                f"{incoming_place!r} for {biography.person_name!r}"
            )
    return conflicts


def validate_existing_person_biographies(
    plan: Mapping[str, PersonBiography] | Iterable[PersonBiography],
) -> None:
    """Read-only API preflight for existing Person biography conflicts.

    Runs before any write, so a clash is reported before the first record changes.
    For each planned biography, every Person whose identity key matches is checked.
    A stored birth or death date that does not overlap the planned span is a
    conflict, and so is a stored place that is not equivalent to the planned place.
    All conflicts are collected and raised together as
    ``PersonBiographyConflictError``. The only requests are GETs to ``persons``,
    ``timespans``, and ``locations``. An empty plan returns at once, with no request.
    """
    biographies = _plan_values(plan)
    if not biographies:
        return
    aliases = load_person_taxonomy_synonyms().aliases
    people = _as_object_list(api_get("persons"))
    people_by_identity = _people_by_identity(people, aliases)
    timespans = {
        str(item.get("id")): item
        for item in _as_object_list(api_get("timespans"))
        if item.get("id") is not None
    }
    location_cache: dict[str, str | None] = {}
    conflicts = []

    for biography in biographies:
        for person in people_by_identity.get(biography.identity_key, []):
            conflicts.extend(_timespan_conflicts(biography, person, timespans))
            conflicts.extend(_place_conflicts(biography, person, location_cache))

    if conflicts:
        raise PersonBiographyConflictError(conflicts)
