"""API client for Memory Map Toolkit Django REST API.

Call ``login()`` once before any request. It stores the session cookie and the
CSRF header that the ``api_*`` helpers send on every call. Those helpers retry
dropped connections, for example while the development server reloads.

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

import os
import re
import time
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any, NamedTuple

import requests
from requests.exceptions import ConnectionError as ReqConnectionError

from models import Interview
from person_taxonomy import person_taxonomy_alias, person_taxonomy_key
from utils import clean_str, is_empty

# ---------------------------------------------------------------------------
# Session & config
# ---------------------------------------------------------------------------

BASE_URL = os.environ.get("MMT_API_URL", "http://localhost:8000/en/motm/api")
LOGIN_URL = os.environ.get("MMT_LOGIN_URL", "http://localhost:8000/admin/login/")

SESSION = requests.Session()

_MAX_RETRIES = 5
_RETRY_DELAY = 3  # seconds


def _retry(fn, *args, **kwargs):  # type: ignore[no-untyped-def]
    """Retry *fn* on connection errors (e.g. Django auto-reload).

    Connection errors, chunked-encoding errors, and ``ConnectionResetError``
    make the function wait ``_RETRY_DELAY`` seconds and try again, for up to
    ``_MAX_RETRIES`` attempts. The last error is re-raised if every attempt
    fails. HTTP error statuses are not retried; callers check them with
    ``raise_for_status()``.

    An import runs for minutes against the development server, which drops
    connections while Django reloads. Without this wrapper one reload would
    abort the run partway through. A request that reached the server before
    the connection dropped is sent again, so a retried POST can create a
    duplicate record.
    """
    for attempt in range(1, _MAX_RETRIES + 1):
        try:
            return fn(*args, **kwargs)
        except (
            ReqConnectionError,
            requests.exceptions.ChunkedEncodingError,
            ConnectionResetError,
        ) as exc:
            if attempt == _MAX_RETRIES:
                raise
            print(
                f"  \u21bb connection lost (attempt {attempt}/{_MAX_RETRIES}), "
                f"retrying in {_RETRY_DELAY}s \u2026 ({exc.__class__.__name__})"
            )
            time.sleep(_RETRY_DELAY)
    raise RuntimeError("unreachable")  # keeps pyright happy


def login(username="admin", password="admin"):
    """Authenticate with the Django admin and configure CSRF headers.

    Sends a GET and then a POST to ``LOGIN_URL``, then sets ``X-CSRFToken`` and
    ``Referer`` headers on ``SESSION`` so that later write requests carry the
    CSRF token. The defaults are ``admin`` and ``admin``, which is what the
    notebooks use when they call ``login()`` with no arguments. Prints
    ``Authenticated`` or ``Login failed`` and returns ``True`` only when a
    ``sessionid`` cookie was set. A missing ``csrftoken`` cookie raises
    ``KeyError``; network errors from ``requests`` propagate.
    """
    SESSION.get(LOGIN_URL)
    SESSION.post(
        LOGIN_URL,
        data={
            "username": username,
            "password": password,
            "csrfmiddlewaretoken": SESSION.cookies["csrftoken"],
            "next": "/admin/",
        },
    )
    SESSION.headers["X-CSRFToken"] = SESSION.cookies.get("csrftoken") or ""
    SESSION.headers["Referer"] = LOGIN_URL
    ok = bool(SESSION.cookies.get("sessionid"))
    print("Authenticated" if ok else "Login failed")
    return ok


# ---------------------------------------------------------------------------
# Generic REST helpers
# ---------------------------------------------------------------------------


def api_get(endpoint, params=None):
    """Return all objects from a list endpoint, or one detail body.

    ``endpoint`` is relative to ``BASE_URL`` and ``params`` holds query filters
    such as ``{"search": name}``. A single request returns only one page, so the
    helper asks for up to 10000 rows and follows the DRF ``next`` links until
    the list is complete. Query parameters go on the first request only, because
    each ``next`` link already carries them. A response without a ``results``
    key, such as a plain list or a single object from ``persons/<id>``, is
    returned as parsed JSON unchanged. Error statuses raise ``HTTPError``.
    """
    request_params = dict(params or {})
    request_params.setdefault("limit", 10000)
    url = f"{BASE_URL}/{endpoint}/"
    results = []

    while url:
        resp = _retry(SESSION.get, url, params=request_params)
        resp.raise_for_status()
        data = resp.json()
        if not isinstance(data, dict) or "results" not in data:
            return data
        results.extend(data["results"])
        url = data.get("next")
        # DRF's next URL already contains the original query parameters.
        request_params = None

    return results


def api_post(endpoint, payload, fail_on_error=True):
    """Create one object at *endpoint* and return the parsed JSON response.

    An error status makes the function print the response body before raising
    or returning. For validation errors that body names the rejected field,
    which ``raise_for_status()`` alone would hide. With ``fail_on_error=False``
    the function returns ``None`` instead of raising, for callers that can skip a
    rejected record, such as ``events.py`` and ``locations/entities.py``. With the
    default ``True``, an error status raises ``HTTPError``. Connection errors are
    retried by ``_retry``.
    """
    resp = _retry(SESSION.post, f"{BASE_URL}/{endpoint}/", json=payload)
    if resp.status_code >= 400:
        error_msg = f"API Error {resp.status_code}: {resp.text}"
        print(f"  ⚠️ {error_msg}")
        if not fail_on_error:
            return None
    resp.raise_for_status()
    return resp.json()


def api_patch(endpoint, obj_id, payload):
    resp = _retry(SESSION.patch, f"{BASE_URL}/{endpoint}/{obj_id}/", json=payload)
    resp.raise_for_status()
    return resp.json()


def api_delete(endpoint, obj_id):
    resp = _retry(SESSION.delete, f"{BASE_URL}/{endpoint}/{obj_id}/")
    resp.raise_for_status()


def api_bulk_upsert(endpoint, items):
    """Create or update many objects in one request.

    The request goes to the viewset's ``bulk_upsert`` action. Each item is
    matched against its ``bulk_lookup_field``, compared case-insensitively on the
    server. A match is updated and any other item is created. One request
    replaces a POST per row, which avoids a round trip for every record and lets
    a rerun update rows in place. Per-item failures do not raise; they are listed
    under ``errors``, next to ``created``, ``updated``, ``created_items``, and
    ``updated_items`` in the returned dict.
    """
    resp = _retry(
        SESSION.post, f"{BASE_URL}/{endpoint}/bulk_upsert/", json={"items": items}
    )
    resp.raise_for_status()
    return resp.json()


def api_bulk_update(endpoint, items):
    """Update many objects by ID in one request.

    The request goes to the ``bulk_update`` action. Each item must include its
    database ``id``, and the other fields are applied as a partial update. Items
    without an ``id``, or with an ID the server does not know, are reported under
    ``errors`` rather than raised. Callers already hold the IDs, as
    ``locations/db.py`` does when it sets each location's region, so no lookup is
    needed. The returned dict holds ``updated``, ``errors``, and ``updated_items``.
    """
    resp = _retry(
        SESSION.patch, f"{BASE_URL}/{endpoint}/bulk_update/", json={"items": items}
    )
    resp.raise_for_status()
    return resp.json()


def api_bulk_create(endpoint, items):
    """Create many objects in one request (no matching/upsert).

    Nothing is matched, so sending the same batch twice creates duplicates. Use
    it only when every item is known to be new; ``api_bulk_upsert`` is the
    idempotent choice. Per-item failures are listed under ``errors`` rather than
    raised. The returned dict holds ``created``, ``errors``, and ``items``. No
    module in ``import/`` calls this helper yet.
    """
    resp = _retry(
        SESSION.post, f"{BASE_URL}/{endpoint}/bulk_create/", json={"items": items}
    )
    resp.raise_for_status()
    return resp.json()


# ---------------------------------------------------------------------------
# String utilities  (canonical definitions live in utils.py)
# ---------------------------------------------------------------------------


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


def _clean_person_name(value):
    value = clean_str(value)
    value = re.sub(r"\([^)]*\)", "", value)
    return " ".join(value.split()).strip(" ,\u2013-")


def _normalize_person_name(value):
    """Normalize a workbook name for comparison with split Person fields.

    Runs ``_clean_person_name`` to drop parenthetical role notes and stray
    punctuation, then casefolds the result, so ``Frau Doktor Nelken (Tante 2)``
    and ``frau doktor nelken`` compare equal. Stored Persons keep given and
    family names in separate fields, so ``_name_tokens`` and the search terms
    built by ``get_person_id`` both start from this normalized text.
    """
    return _clean_person_name(value).casefold()


def _name_tokens(value):
    return _normalize_person_name(value).split()


def _is_subsequence(needles, haystack):
    iterator = iter(haystack)
    return all(any(token == candidate for candidate in iterator) for token in needles)


def _person_alias_target(value):
    return person_taxonomy_alias(value)


def _person_identity_key(person):
    """Return the taxonomy key that identifies a stored Person by name.

    A Person can hold a current and a previous given or family name after a
    reviewed rename. Every given and family name pair, in both orders, is tried
    against ``person_taxonomy_alias``, and the key of the first alias target
    found is returned. A renamed Person therefore still matches its reviewed
    alias. If no pair is an alias, the key is built from the current
    ``family, given`` fields. ``get_person_id`` uses this key to find duplicates
    of an alias target before merging them.
    """
    given_names = dict.fromkeys(
        name
        for name in (person.get("given_name"), person.get("previous_given_name"))
        if name
    )
    family_names = dict.fromkeys(
        name
        for name in (person.get("family_name"), person.get("previous_family_name"))
        if name
    )
    for given_name in given_names:
        for family_name in family_names:
            for variant in (
                f"{given_name} {family_name}",
                f"{family_name}, {given_name}",
            ):
                target = person_taxonomy_alias(variant)
                if target:
                    return person_taxonomy_key(target)
    given_name = person.get("given_name", "")
    family_name = person.get("family_name", "")
    return person_taxonomy_key(f"{family_name}, {given_name}")


def _canonical_person_parts(label):
    """Split a ``Family, Given`` alias target into ``(given, family)``.

    The split happens at the first comma, and both parts are stripped. Returns
    ``None`` when there is no comma or either part is blank. Alias targets from
    ``person_taxonomy`` use the ``Family, Given`` form, but the API stores the
    two names in separate fields, so ``get_person_id`` needs this split before it
    creates or patches a Person.
    """
    if "," not in label:
        return None
    family_name, given_name = label.split(",", 1)
    given_name = given_name.strip()
    family_name = family_name.strip()
    if not given_name or not family_name:
        return None
    return given_name, family_name


def _find_person_by_name(persons, raw_name):
    """Find one existing Person represented by a combined source name.

    Source sheets normally contain ``given family`` while the API returns
    separate fields. A first-name-plus-family match also handles database
    records with an additional middle name, such as ``Paul Avraham Alsberg``
    versus the source label ``Paul Alsberg``. An exact comparison would miss
    those records and create duplicates.

    Every source token must occur, in order, among the stored given and family
    tokens, and the first and last tokens must agree. Candidates rank by an exact
    full-name match, then an exact family-name match, then the shorter stored
    name. Returns the Person dict of the best candidate, or ``None`` when the
    source name has fewer than two tokens, nothing matches, or the top two
    candidates tie.
    """
    source_tokens = _name_tokens(raw_name)
    if len(source_tokens) < 2:
        return None

    candidates = []
    for person in persons:
        given_tokens = _name_tokens(person.get("given_name"))
        family_tokens = _name_tokens(person.get("family_name"))
        full_tokens = given_tokens + family_tokens
        if not full_tokens:
            continue
        exact_full = full_tokens == source_tokens
        exact_family = family_tokens == source_tokens[-1:]
        matching_edges = (
            full_tokens[0] == source_tokens[0] and full_tokens[-1] == source_tokens[-1]
        )
        if not matching_edges or not _is_subsequence(source_tokens, full_tokens):
            continue
        candidates.append(
            ((exact_full, exact_family, matching_edges, -len(full_tokens)), person)
        )
    if not candidates:
        return None
    candidates.sort(key=lambda candidate: candidate[0], reverse=True)
    best_score, best_person = candidates[0]
    if len(candidates) > 1 and candidates[1][0] == best_score:
        return None
    return best_person


def _is_split_of_canonical_name(person, given, family):
    """Return True when a duplicate stores the canonical name split differently.

    A source label without a surname, such as the sheet ``Tante 1``, was once
    stored as given ``Tante`` and family ``1``. Names that re-split the same
    tokens carry no previous-name information, so the caller renames them
    before the merge instead of letting the merge copy the fragments into
    ``previous_*`` fields.
    """
    if (person.get("given_name"), person.get("family_name")) == (given, family):
        return False
    stored_tokens = _name_tokens(person.get("given_name")) + _name_tokens(
        person.get("family_name")
    )
    return bool(stored_tokens) and stored_tokens in (
        _name_tokens(given),
        _name_tokens(f"{given} {family}"),
    )


class _PersonName(NamedTuple):
    """Stored name fields, search name, and cache identity derived from one source name."""

    given: str
    family: str
    search_name: str
    identity_key: str


def _person_name_parts(raw_name, alias_target):
    """Derive the name fields that ``get_person_id`` stores, searches, and caches under.

    A usable reviewed alias target (``Family, Given``) supplies the canonical names.
    Otherwise the last word of the cleaned name is the family name and the rest is
    the given name, and a single word fills both fields. The identity key is built
    from the ``Family, Given`` label in either case.
    """
    canonical_parts = _canonical_person_parts(alias_target) if alias_target else None
    if canonical_parts:
        given, family = canonical_parts
        return _PersonName(
            given,
            family,
            f"{given} {family}",
            person_taxonomy_key(f"{family}, {given}"),
        )
    display_name = _clean_person_name(raw_name)
    parts = display_name.split()
    if len(parts) > 1:
        given = " ".join(parts[:-1])
        family = parts[-1]
        label = f"{family}, {given}"
    else:
        given = family = label = display_name
    return _PersonName(given, family, raw_name, person_taxonomy_key(label))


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


def _pick_alias_person(identity_matches, identifier_matches, identity_key):
    """Choose the Person a reviewed alias resolves to, or ``None`` when there is no candidate.

    A Person matched by identifier wins, and the lowest ID breaks a tie. Otherwise
    ``identity_matches`` is sorted in place: a Person whose stored name already equals
    the alias key comes first, then a Person with an identifier, then the lowest ID.
    """
    if identifier_matches:
        return min(identifier_matches, key=lambda person: person["id"])
    identity_matches.sort(
        key=lambda person: (
            person_taxonomy_key(
                f"{person.get('family_name', '')}, {person.get('given_name', '')}"
            )
            != identity_key,
            not bool(person.get("identifier")),
            person["id"],
        )
    )
    return identity_matches[0] if identity_matches else None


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


def _check_alias_identifier(match, raw_name, identifier):
    """Raise ``ValueError`` when *match* already has a different identifier than the one requested."""
    if identifier and match.get("identifier") and match.get("identifier") != identifier:
        raise ValueError(
            f"Reviewed Person alias {raw_name!r} resolves to Person "
            f"{match['id']} with identifier {match['identifier']!r}, "
            f"not requested identifier {identifier!r}."
        )


def _previous_name_updates(match, given, family):
    """Return the ``previous_*`` fields to store when a Person is renamed.

    A stored name that differs from the canonical one is kept as the previous name,
    but only while the matching previous field is still empty.
    """
    previous_names = {}
    if (
        not match.get("previous_given_name")
        and match.get("given_name")
        and match.get("given_name") != given
    ):
        previous_names["previous_given_name"] = match.get("given_name", "")
    if (
        not match.get("previous_family_name")
        and match.get("family_name")
        and match.get("family_name") != family
    ):
        previous_names["previous_family_name"] = match.get("family_name", "")
    return previous_names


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


def normalize_interview_id(value):
    """Return the archive-ID format used by the Interview table.

    Source files sometimes omit zero-padding, so ``IS_E_170`` becomes
    ``IS_E_00170``. Normalizing here means metadata and citation imports use the
    same lookup key. Blank input returns ``None``. Values that are not an
    uppercase prefix, one letter, and digits are returned trimmed but unchanged.
    """
    archive_id = clean_str(value)
    if not archive_id:
        return None
    match = re.fullmatch(r"([A-Z]+_[A-Z])_(\d+)", archive_id)
    if not match:
        return archive_id
    return f"{match.group(1)}_{match.group(2).zfill(5)}"


def normalize_interview_date(value):
    """Convert supported spreadsheet date values to an ISO date string.

    ``datetime`` and ``date`` objects are converted directly. Text is accepted as
    ``dd.mm.yyyy`` or ``yyyy-mm-dd``. Blank cells and anything else return
    ``None``. A year-only source value is intentionally ignored because the
    database field is a full ``DateField`` and a fabricated month/day would
    mislead.
    """
    if is_empty(value):
        return None
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    raw_value = clean_str(value)
    for date_format in ("%d.%m.%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(raw_value, date_format).date().isoformat()
        except ValueError:
            continue
    return None


def normalize_interview_type(value):
    """Normalize the metadata workbook's interview-type label.

    The workbook writes labels such as ``Interview (oral)``. The ``Interview``
    prefix and the surrounding brackets are removed, leaving ``oral``. Blank
    cells and cells that start with ``#`` return an empty string.
    """
    interview_type = clean_str(value)
    if not interview_type or interview_type.startswith("#"):
        return ""
    interview_type = re.sub(r"^Interview\s*", "", interview_type, flags=re.IGNORECASE)
    return interview_type.strip("()")


@dataclass(frozen=True)
class InterviewDetails:
    """Optional metadata for one Interview payload.

    Passed as ``details`` to ``build_interview_payload``. A field left at its default
    is omitted from the payload.
    """

    interview_type: str | None = None
    interview_date: Any = None
    place: str | None = None
    urls: Sequence[int] | None = None

    @classmethod
    def from_interview(
        cls, interview: Interview, *, urls: Sequence[int] | None = None
    ) -> InterviewDetails:
        """Build the details for one metadati ``Interview`` record.

        Copies ``type``, ``date``, and ``place`` from the record. The interviewer
        and archive ID are not included: the interviewer is a Person ID that the
        caller resolves, and the archive ID goes to ``build_interview_payload`` as
        its own argument. ``urls`` holds the URL IDs that the caller created for
        ``interview.url``, because the record stores the URL as text.
        """
        return cls(
            interview_type=interview.type,
            interview_date=interview.date,
            place=interview.place,
            urls=urls,
        )


def build_interview_payload(
    archive_id, *, interviewee=None, interviewer=None, details=None
):
    """Build the canonical Interview payload shared by all importers.

    Returns ``None`` when *archive_id* is blank. ``interviewee`` and ``interviewer``
    are added when they have a value. ``details`` (an ``InterviewDetails``, empty by
    default) supplies the rest: ``interview_type`` and ``place`` are added whenever
    they are not ``None``, and ``urls`` whenever it is non-empty. The archive ID and
    the date are normalized by ``normalize_interview_id`` and
    ``normalize_interview_date``, and an unparseable date is dropped without an error.
    Both importers build the same shape, so ``upsert_interviews`` can merge their
    payloads by archive ID.
    """
    archive_id = normalize_interview_id(archive_id)
    if not archive_id:
        return None
    details = details or InterviewDetails()

    payload = {"archive_id": archive_id}
    if interviewee:
        payload["interviewee"] = interviewee
    if interviewer:
        payload["interviewer"] = interviewer
    if details.interview_type is not None:
        payload["interview_type"] = normalize_interview_type(details.interview_type)
    if details.interview_date is not None:
        normalized_date = normalize_interview_date(details.interview_date)
        if normalized_date:
            payload["date"] = normalized_date
    if details.place is not None:
        payload["place"] = clean_str(details.place)
    if details.urls:
        payload["urls"] = list(details.urls)
    return payload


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


def parse_interview_id_from_quelle(quelle):
    """Extract the interview ID from a quelle Markdown link.

    Used when a Belege row leaves ``interview_id`` blank. The ``quelle`` column
    is expected in this form, with the archive ID in brackets::

        Interviewer Name – [IS_E_00124](https://dgd.ids-mannheim.de/...)

    The bracketed text must be an uppercase prefix, one letter, and digits.
    Numbers without zero-padding, such as ``IS_E_170``, are normalized with
    ``normalize_interview_id``. Blank input and text without such an ID return
    ``None``. ``belege.archive_id_for_row`` is the caller.
    """
    if is_empty(quelle):
        return None
    match = re.search(r"\[([A-Z]+_[A-Z]_\d+)\]", quelle)
    return normalize_interview_id(match.group(1)) if match else None


# ---------------------------------------------------------------------------
# Timespans
# ---------------------------------------------------------------------------

_timespan_cache = {}


def get_or_create_timespan(start, end, certainty=None):
    """Get or create a Timespan object.

    Only ``_timespan_cache`` is checked before the POST. The API is not searched,
    and the Timespan model has no uniqueness rule, so importing the same range in
    two runs creates two records. Blank values are left out of the payload, and
    when start, end, and certainty are all blank the function returns ``None``
    without a request. Values are sent as ``str()``. Called by ``events.py`` and
    ``person_biography/importer.py``. HTTP errors from the POST propagate.
    """
    key = (str(start), str(end), certainty)
    if key in _timespan_cache:
        return _timespan_cache[key]
    payload = {}
    if start:
        payload["start"] = str(start)
    if end:
        payload["end"] = str(end)
    if certainty:
        payload["certainty"] = certainty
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
