"""Person lookup and creation from metadati records.

A metadati record refers to people who may already exist in the Memory Map API:
the main person, interviewers named in the sources, and relatives in the family
table. ``get_or_create_person`` returns the existing Person when it can find
one, and creates the Person otherwise. Matching by identifier and by name is what
lets an import be repeated without entering the same person twice.

Names are first normalized through the reviewed Personae names in
``person_taxonomy``. ``PERSON_METADATA_FIELDS`` lists the workbook fields that
are copied onto the Person record. Lifespans are handled by ``timespans``, and
HTTP calls go through ``api_client``. The callers are ``importer``,
``interviews``, and ``relationships``.
"""

from __future__ import annotations

from dataclasses import replace

from api_client import api_get, api_patch, api_post
from metadati.timespans import _maybe_update_lifespan, get_or_create_timespan
from models import PersonRecord
from person_taxonomy import canonical_person_name, person_taxonomy_alias
from utils import is_empty

_person_cache: dict = {}

PERSON_METADATA_FIELDS = (
    "education",
    "occupation_at_emigration",
    "occupation_at_source",
    "residence_at_source",
)


def _cache_key(given_name, family_name):
    """Return the lowercase key under which a Person is kept in ``_person_cache``.

    Missing names become empty strings, so the key never contains None.
    """
    return ((given_name or "").lower(), (family_name or "").lower())


def _metadata_payload(data: PersonRecord):
    """Return the non-empty workbook metadata fields for a Person payload.

    This covers ``PERSON_METADATA_FIELDS`` and the persecution group, which
    becomes ``description``. Empty cells are left out, so an empty cell never
    clears a stored value. A non-empty value is sent and replaces the stored
    one.
    """
    payload = {
        field: getattr(data, field)
        for field in PERSON_METADATA_FIELDS
        if not is_empty(getattr(data, field))
    }
    prosecuted_group = data.attributes.get("ns_persecution_group")
    if not is_empty(prosecuted_group):
        payload["description"] = prosecuted_group
    return payload


def _resolve_person_names(data: PersonRecord):
    """Replace the names with their reviewed forms from ``person_taxonomy``.

    Returns ``(record, given_name, family_name)``. The input is never changed.
    When the reviewed names differ from the source, ``record`` is a new
    ``PersonRecord`` with the reviewed names. A source spelling that differs is
    kept as the previous name, unless the record already has one.
    """
    source_given_name = data.given_name
    source_family_name = data.family_name
    canonical = canonical_person_name(source_given_name, source_family_name)
    if canonical is not None:
        given_name, family_name = canonical.given_name, canonical.family_name
    else:
        given_name, family_name = source_given_name, source_family_name
    if (given_name, family_name) != (source_given_name, source_family_name):
        changes = {"given_name": given_name, "family_name": family_name}
        if (
            not data.previous_given_name
            and source_given_name
            and source_given_name != given_name
        ):
            changes["previous_given_name"] = source_given_name
        if (
            not data.previous_family_name
            and source_family_name
            and source_family_name != family_name
        ):
            changes["previous_family_name"] = source_family_name
        data = replace(data, **changes)
    return data, given_name, family_name


def _update_existing(existing, data: PersonRecord, identifier, given_name, family_name):
    """Send one PATCH with the workbook values for a matched Person.

    ``existing`` is the Person dict from the API. Gender, identifier, and
    previous names are filled only where the stored Person has none. Given and
    family names are set to the resolved names when they differ. The metadata
    fields from ``_metadata_payload`` are always included. The PATCH is sent
    only when the patch is non-empty.
    """
    patch = _metadata_payload(data)
    if existing:
        if data.gender and not existing.get("gender"):
            patch["gender"] = data.gender
        if identifier and not existing.get("identifier"):
            patch["identifier"] = identifier
        if existing.get("given_name") != given_name:
            patch["given_name"] = given_name or ""
        if existing.get("family_name") != family_name:
            patch["family_name"] = family_name or ""
        if data.previous_given_name and not existing.get("previous_given_name"):
            patch["previous_given_name"] = data.previous_given_name
        if data.previous_family_name and not existing.get("previous_family_name"):
            patch["previous_family_name"] = data.previous_family_name
    if patch:
        api_patch("persons", existing["id"], patch)


def _match_by_alias(
    source_name, identifier, data: PersonRecord, given_name, family_name
):
    """Resolve a reviewed alias through ``api_client.get_person_id``, then update it.

    Returns the Person ID, or None when ``get_person_id`` finds none. The Person
    is then read, has its lifespan and fields updated, and is cached.
    """
    from api_client import get_person_id

    person_id = get_person_id(source_name, source_name, identifier=identifier)
    if not person_id:
        return None
    existing = api_get(f"persons/{person_id}")
    _maybe_update_lifespan(person_id, data)
    _update_existing(existing, data, identifier, given_name, family_name)
    _person_cache[_cache_key(given_name, family_name)] = person_id
    return person_id


def _adopt_unidentified_namesake(given_name, family_name, identifier):
    """Find a same-name Person without an identifier, and give it ``identifier``.

    The search is by family name, and a match has equal given and family names,
    ignoring case. The PATCH that sets the identifier is sent only when a match is
    found. Returns the matched Person dict, or None.
    """
    existing = api_get("persons", params={"search": family_name})
    match = next(
        (
            p
            for p in existing
            if not p.get("identifier")
            and p.get("given_name", "").casefold() == given_name.casefold()
            and p.get("family_name", "").casefold() == family_name.casefold()
        ),
        None,
    )
    if match:
        api_patch("persons", match["id"], {"identifier": identifier})
    return match


def _create_identified_person(data: PersonRecord, identifier, given_name, family_name):
    """Create a Person that carries an identifier, and return its ID.

    The payload holds the identifier, names, metadata, lifespan, gender, previous
    names, and description. The lifespan is created by ``get_or_create_timespan``
    before the POST. The new Person is cached.
    """
    payload = {
        "identifier": identifier,
        "given_name": given_name or "",
        "family_name": family_name or "",
    }
    payload.update(_metadata_payload(data))
    lifespan_id = get_or_create_timespan(start=data.birth_date, end=data.death_date)
    if lifespan_id:
        payload["lifespan"] = lifespan_id
    if data.gender:
        payload["gender"] = data.gender
    if data.previous_given_name:
        payload["previous_given_name"] = data.previous_given_name
    if data.previous_family_name:
        payload["previous_family_name"] = data.previous_family_name
    if data.attributes.get("ns_persecution_group"):
        payload["description"] = data.attributes["ns_persecution_group"]
    created = api_post("persons", payload)
    _person_cache[_cache_key(given_name, family_name)] = created["id"]
    return created["id"]


def _match_by_identifier(data: PersonRecord, identifier, given_name, family_name):
    """Find the Person by identifier, or create one, and return its ID.

    The Person is matched by identifier first. Failing that, a same-name Person
    without an identifier adopts the identifier. A match has its lifespan and
    fields updated. Without a match, a Person is created.
    """
    existing = api_get("persons", params={"search": identifier})
    match = next((p for p in existing if p.get("identifier") == identifier), None)
    if not match and not is_empty(given_name) and not is_empty(family_name):
        match = _adopt_unidentified_namesake(given_name, family_name, identifier)
    if match:
        _person_cache[(match["given_name"].lower(), match["family_name"].lower())] = (
            match["id"]
        )
        _maybe_update_lifespan(match["id"], data)
        _update_existing(match, data, identifier, given_name, family_name)
        return match["id"]
    return _create_identified_person(data, identifier, given_name, family_name)


def _find_by_name(given_name, family_name):
    """Return the first Person whose names match case-insensitively, or None.

    The API is searched by family name, and the results are compared on both
    names.
    """
    existing = api_get("persons", params={"search": family_name})
    return next(
        (
            p
            for p in existing
            if p["given_name"].lower() == given_name.lower()
            and p["family_name"].lower() == family_name.lower()
        ),
        None,
    )


def _match_or_create_by_name(data: PersonRecord, identifier, given_name, family_name):
    """Match a Person by the local cache or by name, or create one, and return its ID.

    The local cache is checked first, and a cached Person is patched with the
    metadata. A name match through the API has its lifespan and fields updated.
    Without a match, a Person is created. The cache and the name search are used
    only when both name parts are present.
    """
    key = _cache_key(given_name, family_name)
    has_full_name = not is_empty(given_name) and not is_empty(family_name)
    if has_full_name and key in _person_cache:
        _maybe_update_lifespan(_person_cache[key], data)
        api_patch("persons", _person_cache[key], _metadata_payload(data))
        return _person_cache[key]

    if has_full_name:
        match = _find_by_name(given_name, family_name)
        if match:
            _person_cache[key] = match["id"]
            _maybe_update_lifespan(match["id"], data)
            _update_existing(match, data, identifier, given_name, family_name)
            return match["id"]

    payload = {"given_name": given_name or "", "family_name": family_name or ""}
    payload.update(_metadata_payload(data))
    if data.gender:
        payload["gender"] = data.gender
    lifespan_id = get_or_create_timespan(start=data.birth_date, end=data.death_date)
    if lifespan_id:
        payload["lifespan"] = lifespan_id
    created = api_post("persons", payload)
    _person_cache[key] = created["id"]
    return created["id"]


def get_or_create_person(data: PersonRecord, identifier=None):
    """Match or create a Person from one ``PersonRecord`` and return its ID.

    ``data`` holds the names, dates, gender, and metadata of one person. The
    names are first replaced by their reviewed forms from ``person_taxonomy``,
    and the source spelling is kept as a previous name when it differs. The
    record itself is not changed. A
    reviewed alias is resolved first, through ``api_client.get_person_id``.
    Otherwise, with an identifier, the Person is found by identifier, or by a
    case-insensitive name match among Persons without one, which then receives
    the identifier. Without an identifier, the local cache is checked first, then
    the name match. A match has its lifespan and fields updated, and an unmatched
    person is created. Returns None when neither name part is present.
    """
    source_name = " ".join(part for part in (data.given_name, data.family_name) if part)
    data, given_name, family_name = _resolve_person_names(data)
    alias_target = person_taxonomy_alias(source_name)

    if is_empty(given_name) and is_empty(family_name):
        return None
    if alias_target:
        return _match_by_alias(source_name, identifier, data, given_name, family_name)
    if identifier:
        return _match_by_identifier(data, identifier, given_name, family_name)
    return _match_or_create_by_name(data, identifier, given_name, family_name)
