"""API client for Memory Map Toolkit Django REST API.

Call ``login()`` once before any request. It stores the session cookie and the
CSRF header that the ``api_*`` helpers send on every call. Those helpers retry
dropped connections, for example while the development server reloads. They live
in ``api_http.py``; the Person name rules are in ``person_names.py`` and the
Interview payload builders in ``interview_payloads.py``. This module re-exports
them, so importers and tests keep one import point.

On top of them, the module provides get-or-create functions for concepts
(``get_or_create_concept``), persons (``get_person_id``), timespans
(``get_or_create_timespan``), and URLs (``get_or_create_url``), plus the
Interview helpers shared by the metadata and Belege importers. Source rows
refer to the same record many times, so most of these functions search the API
before creating and keep resolved IDs in module-level caches. The caches last
for the whole process, so a record deleted or renamed in the database while the
process runs is still resolved from the cache.

Usage::

    from api_client import get_person_id, login

    login()  # reads MMT_LOGIN_URL, defaults to the local dev server
    person_id = get_person_id("Helena Weinberg", "Helena Weinberg")
"""

from __future__ import annotations

from api_http import (
    BASE_URL,
    LOGIN_URL,
    SESSION,
    api_bulk_create,
    api_bulk_update,
    api_bulk_upsert,
    api_delete,
    api_get,
    api_patch,
    api_post,
    login,
)
from interview_payloads import (
    InterviewDetails,
    build_interview_payload,
    normalize_interview_date,
    normalize_interview_id,
    normalize_interview_type,
    parse_interview_id_from_quelle,
)
from person_names import (
    _check_alias_identifier,
    _find_person_by_name,
    _is_split_of_canonical_name,
    _normalize_person_name,
    _person_alias_target,
    _person_identity_key,
    _person_name_parts,
    _pick_alias_person,
    _previous_name_updates,
)
from person_taxonomy import person_taxonomy_key
from utils import clean_str

# Names that importers, tests, and notebooks take from this module.
__all__ = [
    "BASE_URL",
    "LOGIN_URL",
    "SESSION",
    "InterviewDetails",
    "api_bulk_create",
    "api_bulk_update",
    "api_delete",
    "build_interview_payload",
    "login",
    "normalize_interview_date",
    "normalize_interview_type",
    "parse_interview_id_from_quelle",
]

# ---------------------------------------------------------------------------
# Concepts
# ---------------------------------------------------------------------------

_concept_cache = {}


def _new_concept_payload(label, parent_id, icon):
    """Return the POST body for a concept that does not exist yet."""
    payload = {"label": label}
    if parent_id is not None:
        payload["parent"] = parent_id
    if icon:
        payload["icon"] = icon
    return payload


def _find_concept(label, parent_id):
    """Return the concept with this label, ignoring case, under *parent_id*, or ``None``."""
    existing = api_get("concepts", params={"search": label})
    return next(
        (
            c
            for c in existing
            if c["label"].casefold() == label.casefold()
            and c.get("parent") == parent_id
        ),
        None,
    )


def _sync_concept_icon(match, icon):
    """Set *icon* on an existing concept that has no icon yet."""
    if icon and not match.get("icon"):
        api_patch("concepts", match["id"], {"icon": icon})


def _created_concept_id(created):
    """Return the ID from a concept creation response, or ``None`` after printing the problem.

    The BulkMixin answers with a list, so its first item is used. An empty list or
    a response without an ``id`` is printed and returns ``None``.
    """
    if isinstance(created, list):
        if not created:
            print(f"ERROR: Empty response when creating concept: {created}")
            return None
        created = created[0]
    concept_id = created.get("id")
    if not concept_id:
        print(f"ERROR: No 'id' in concept creation response: {created}")
        return None
    return concept_id


def get_or_create_concept(label, parent_id=None, icon=None, identity=None):
    """Get or create a concept.

    The lookup matches an existing concept by label, ignoring case, and by
    parent, so the same label can exist under different parents. Only the first
    ``" > "`` splits the label: ``"Gegenstand > Grammophon"`` creates
    ``Grammophon`` under ``Gegenstand``, but ``"A > B > C"`` stores ``"B > C"``
    as one child of ``A``. ``icon`` is set on creation and added to an existing
    match only when that match has none. ``identity`` extends the in-memory
    cache key and does not change the database lookup. Returns ``None`` for
    blank, ``nan``, or ``None`` labels and when the response has no ID. HTTP
    errors propagate. The chronotopi notebook passes this function to
    ``import_taxonomy`` as its concept creator.
    """
    label = label.strip()
    if not label or label in ("nan", "None"):
        return None

    # Handle hierarchical labels like "Parent > Child"
    if " > " in label and parent_id is None:
        parts = [p.strip() for p in label.split(" > ", 1)]
        parent_id = get_or_create_concept(parts[0])
        return get_or_create_concept(
            parts[1], parent_id=parent_id, icon=icon, identity=identity
        )

    key = (identity or label.casefold(), parent_id)
    if key in _concept_cache:
        return _concept_cache[key]
    match = _find_concept(label, parent_id)
    if match:
        _sync_concept_icon(match, icon)
        _concept_cache[key] = match["id"]
        return match["id"]
    concept_id = _created_concept_id(
        api_post("concepts", _new_concept_payload(label, parent_id, icon))
    )
    if concept_id:
        _concept_cache[key] = concept_id
    return concept_id


# ---------------------------------------------------------------------------
# Persons
# ---------------------------------------------------------------------------

_person_cache = {}


def _search_person_candidates(raw_name, search_name, identifier):
    """Return the distinct Persons the API finds for the name tokens and identifier.

    Each distinct term is searched once, in first-seen order: the raw name, the
    canonical search name, their name tokens, then the identifier when one is given.
    A Person found by several terms is kept once.
    """
    search_terms = [
        raw_name,
        search_name,
        *_normalize_person_name(raw_name).split(),
        *_normalize_person_name(search_name).split(),
    ]
    if identifier:
        search_terms.append(identifier)
    existing_by_id = {}
    for search_term in dict.fromkeys(search_terms):
        for person in api_get("persons", params={"search": search_term}):
            existing_by_id[person["id"]] = person
    return list(existing_by_id.values())


def _merge_alias_duplicates(match, pool, given, family):
    """Merge the other Persons in *pool* into *match* and return the canonical Person.

    A duplicate that stores the canonical name split differently is renamed first,
    so the merge does not copy the fragments into previous-name fields. The refreshed
    record replaces *match* only when the API returns a dict. Returns *match* unchanged
    when *pool* holds no other Person.
    """
    duplicates = {
        person["id"]: person for person in pool if person["id"] != match["id"]
    }
    if not duplicates:
        return match
    for duplicate in duplicates.values():
        if _is_split_of_canonical_name(duplicate, given, family):
            api_patch(
                "persons", duplicate["id"], {"given_name": given, "family_name": family}
            )
    api_post(f"persons/{match['id']}/merge", {"duplicate_ids": list(duplicates)})
    refreshed = api_get(f"persons/{match['id']}")
    return refreshed if isinstance(refreshed, dict) else match


def _update_alias_person(match, given, family, identifier):
    """Patch *match* to the canonical names and, when it has none, the requested identifier."""
    if (
        match.get("given_name") != given
        or match.get("family_name") != family
        or (identifier and match.get("identifier") != identifier)
    ):
        api_patch(
            "persons",
            match["id"],
            {
                "given_name": given,
                "family_name": family,
                **(
                    {"identifier": identifier}
                    if identifier and not match.get("identifier")
                    else {}
                ),
                **_previous_name_updates(match, given, family),
            },
        )


def _resolve_alias_person(candidates, name, raw_name, identifier):
    """Return the canonical Person for a reviewed alias, or ``None`` when there is none.

    Candidates match by identity key or by identifier. The chosen Person absorbs the
    other matches, its names and identifier are updated, and ``ValueError`` is raised
    if its identifier conflicts with the requested one.
    """
    identity_matches = [
        person
        for person in candidates
        if _person_identity_key(person) == name.identity_key
    ]
    identifier_matches = [
        person
        for person in candidates
        if identifier and person.get("identifier") == identifier
    ]
    match = _pick_alias_person(identity_matches, identifier_matches, name.identity_key)
    if match is None:
        return None
    match = _merge_alias_duplicates(
        match, [*identity_matches, *identifier_matches], name.given, name.family
    )
    _check_alias_identifier(match, raw_name, identifier)
    _update_alias_person(match, name.given, name.family, identifier)
    return match


def _remember_person(key, identity_key, person_id):
    """Cache *person_id* under the name key and the identity key, then return it."""
    _person_cache[key] = person_id
    _person_cache[identity_key] = person_id
    return person_id


def get_person_id(protagonist_col, name_col, identifier=None):
    """Get or create a Person from a combined source name.

    ``name_col`` is used unless it is blank, in which case ``protagonist_col`` is
    used. Returns ``None`` when both are blank. Candidates come from API searches
    on the name tokens. Reviewed aliases are matched by identity key, and other
    names by ``_find_person_by_name``. A new Person takes the last word as its
    family name and the rest as its given name, so a single word fills both
    fields.

    A reviewed alias is written in its canonical ``Family, Given`` form. Its
    duplicates, found by identity key, are merged into one Person, and a duplicate
    that stores the name split differently is renamed first. A passed
    ``identifier`` is written when the Person has none, and a conflicting one
    raises ``ValueError``. For other names an identifier only affects the search
    and creation, and a cached name returns at once even when an identifier is
    passed.
    """
    raw_name = clean_str(name_col) or clean_str(protagonist_col)
    if not raw_name:
        return None
    identifier = clean_str(identifier) or None
    alias_target = _person_alias_target(raw_name)
    name = _person_name_parts(raw_name, alias_target)
    key = person_taxonomy_key(raw_name)
    if name.identity_key in _person_cache and not identifier:
        _person_cache[key] = _person_cache[name.identity_key]
        return _person_cache[name.identity_key]
    if not alias_target and key in _person_cache:
        return _person_cache[key]

    candidates = _search_person_candidates(raw_name, name.search_name, identifier)
    if alias_target:
        match = _resolve_alias_person(candidates, name, raw_name, identifier)
    else:
        match = _find_person_by_name(candidates, raw_name)
    if match:
        return _remember_person(key, name.identity_key, match["id"])
    payload = {"given_name": name.given, "family_name": name.family}
    if identifier:
        payload["identifier"] = identifier
    created = api_post("persons", payload)
    return _remember_person(key, name.identity_key, created["id"])


# ---------------------------------------------------------------------------
# Interviews
# ---------------------------------------------------------------------------


def upsert_interviews(payloads):
    """Upsert Interviews and return ``archive_id -> database ID`` plus errors.

    Payloads with the same archive ID are merged into one item before a single
    ``api_bulk_upsert`` request. Within a merge, later non-empty values replace
    earlier ones, and ``urls`` are combined without duplicates. The server
    matches Interviews by archive ID, so a rerun updates them rather than
    creating copies. Metadata and Belege imports share this one write path.

    Returns:
        A tuple of the mapping from normalized archive ID to database ID (for
        created and updated items) and a list of error strings. A failed request
        returns an empty mapping and one error string instead of raising.
    """
    merged_payloads = {}
    for payload in payloads:
        archive_id = normalize_interview_id(payload.get("archive_id"))
        if not archive_id:
            continue
        merged = merged_payloads.setdefault(archive_id, {"archive_id": archive_id})
        for field, value in payload.items():
            if field != "archive_id" and value not in (None, ""):
                if field == "urls":
                    merged[field] = list(
                        dict.fromkeys([*merged.get(field, []), *value])
                    )
                else:
                    merged[field] = value

    if not merged_payloads:
        return {}, []

    try:
        response = api_bulk_upsert("interviews", list(merged_payloads.values()))
    except Exception as exc:
        return {}, [f"interview bulk upsert: {exc}"]

    interview_ids = {}
    for item in [
        *response.get("created_items", []),
        *response.get("updated_items", []),
    ]:
        archive_id = normalize_interview_id(item.get("archive_id"))
        if archive_id and item.get("id") is not None:
            interview_ids[archive_id] = item["id"]

    errors = [
        f"interview {item.get('index', '?')}: {item.get('error', item)}"
        for item in response.get("errors", [])
    ]
    return interview_ids, errors


# ---------------------------------------------------------------------------
# Timespans
# ---------------------------------------------------------------------------

_timespan_cache = {}


def get_or_create_timespan(start, end, certainty=None, label=None):
    """Get or create a Timespan object.

    Only ``_timespan_cache`` is checked before the POST. The API is not searched,
    and the Timespan model has no uniqueness rule, so importing the same range in
    two runs creates two records. Blank values are left out of the payload, and
    when start, end, certainty, and label are all blank the function returns
    ``None`` without a request. Values are sent as ``str()``. ``label`` is the
    source ``date_label`` text, which the app shows instead of the formatted
    dates. Called by ``events.py`` and ``person_biography/importer.py``. HTTP
    errors from the POST propagate.
    """
    key = (str(start), str(end), certainty, label)
    if key in _timespan_cache:
        return _timespan_cache[key]
    payload = {}
    if start:
        payload["start"] = str(start)
    if end:
        payload["end"] = str(end)
    if certainty:
        payload["certainty"] = certainty
    if label:
        payload["label"] = str(label)
    if not payload:
        return None
    created = api_post("timespans", payload)
    _timespan_cache[key] = created["id"]
    return created["id"]


# ---------------------------------------------------------------------------
# URLs
# ---------------------------------------------------------------------------

_url_cache = {}


def get_or_create_url(url_str):
    """Return the ID of the URL record for *url_str*, creating it if missing.

    *url_str* must be a string, because ``None`` raises ``AttributeError``.
    Blank and ``"nan"`` values return ``None``. On each cache miss the helper
    fetches the whole ``urls`` list and matches the exact string. It has to,
    because the server enforces a unique ``url`` field, so a blind POST would fail
    for a URL that already exists. A failed POST is printed and returns ``None``
    rather than raising, so one bad link does not stop an import. Resolved IDs are
    cached in ``_url_cache``. Called by ``events.py`` and ``metadati/interviews.py``.
    """
    url_str = url_str.strip()
    if not url_str or url_str == "nan":
        return None
    if url_str in _url_cache:
        return _url_cache[url_str]
    existing = api_get("urls")
    for u in existing:
        if u["url"] == url_str:
            _url_cache[url_str] = u["id"]
            return u["id"]
    try:
        created = api_post("urls", {"url": url_str})
        _url_cache[url_str] = created["id"]
        return created["id"]
    except Exception as e:
        print(f"  URL creation failed for {url_str}: {e}")
        return None
