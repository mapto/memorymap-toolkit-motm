"""Pure name rules for matching and creating Persons through the API.

``api_client.get_person_id`` searches the API for candidates and then uses these
functions to clean the source name, compare it with the stored given and family
names, and decide which candidate a reviewed alias resolves to. Nothing here
makes a request, so the matching rules can be tested without a server.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from typing import Any, NamedTuple

from person_taxonomy import person_taxonomy_alias, person_taxonomy_key
from utils import clean_str


def _clean_person_name(value: object) -> str:
    value = clean_str(value)
    value = re.sub(r"\([^)]*\)", "", value)
    return " ".join(value.split()).strip(" ,\u2013-")


def _normalize_person_name(value: object) -> str:
    """Normalize a workbook name for comparison with split Person fields.

    Runs ``_clean_person_name`` to drop parenthetical role notes and stray
    punctuation, then casefolds the result, so ``Frau Doktor Nelken (Tante 2)``
    and ``frau doktor nelken`` compare equal. Stored Persons keep given and
    family names in separate fields, so ``_name_tokens`` and the search terms
    built by ``get_person_id`` both start from this normalized text.
    """
    return _clean_person_name(value).casefold()


def _name_tokens(value: object) -> list[str]:
    return _normalize_person_name(value).split()


def _is_subsequence(needles: Sequence[str], haystack: Iterable[str]) -> bool:
    iterator = iter(haystack)
    return all(any(token == candidate for candidate in iterator) for token in needles)


def _person_alias_target(value: str) -> str | None:
    return person_taxonomy_alias(value)


def _person_identity_key(person: dict[str, Any]) -> str:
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


def _canonical_person_parts(label: str) -> tuple[str, str] | None:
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


def _find_person_by_name(
    persons: Iterable[dict[str, Any]], raw_name: str
) -> dict[str, Any] | None:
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


def _is_split_of_canonical_name(
    person: dict[str, Any], given: str, family: str
) -> bool:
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


def _person_name_parts(raw_name: str, alias_target: str | None) -> _PersonName:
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


def _pick_alias_person(
    identity_matches: list[dict[str, Any]],
    identifier_matches: list[dict[str, Any]],
    identity_key: str,
) -> dict[str, Any] | None:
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


def _check_alias_identifier(
    match: dict[str, Any], raw_name: str, identifier: str | None
) -> None:
    """Raise ``ValueError`` when *match* already has a different identifier than the one requested."""
    if identifier and match.get("identifier") and match.get("identifier") != identifier:
        raise ValueError(
            f"Reviewed Person alias {raw_name!r} resolves to Person "
            f"{match['id']} with identifier {match['identifier']!r}, "
            f"not requested identifier {identifier!r}."
        )


def _previous_name_updates(
    match: dict[str, Any], given: str, family: str
) -> dict[str, str]:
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
