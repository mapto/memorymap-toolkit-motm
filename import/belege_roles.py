"""Concept resolvers and role tokens for the Belege import.

A ``mentioned_persons`` cell lists tokens such as ``IS_E_00002_father``. The
text after the last ``_`` is a role suffix, and ``role_concept_ids`` turns the
suffixes into family role concept IDs. ``BelegeResolvers`` carries the optional
callables that ``belege`` uses for topics and roles. The functions make no API
calls themselves; any write happens inside the resolvers that are passed in.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import NamedTuple


class BelegeResolvers(NamedTuple):
    """Optional callables that map source labels to concept IDs.

    ``topic_concept_resolver`` maps each ``concepts`` topic; ``None`` falls back
    to ``get_or_create_concept``. ``role_concept_resolver`` maps the role suffix
    of a ``mentioned_persons`` token, such as ``father``, to a family role
    concept; ``None`` adds no role concepts.
    """

    topic_concept_resolver: Callable[[str], int | None] | None = None
    role_concept_resolver: Callable[[str], int | None] | None = None


def mentioned_tokens(mentioned: str) -> list[str]:
    """Split a ``mentioned_persons`` cell into its non-empty tokens.

    Tokens are separated by commas or newlines and stripped.

    >>> mentioned_tokens("IS_E_00002_self, IS_E_00002_father\\nX")
    ['IS_E_00002_self', 'IS_E_00002_father', 'X']
    """
    return [
        token.strip()
        for token in mentioned.replace("\n", ",").split(",")
        if token.strip()
    ]


def role_concept_ids(
    mentioned: str, role_resolver: Callable[[str], int | None]
) -> list[int]:
    """Resolve the role suffixes of a ``mentioned_persons`` cell to concept IDs.

    A role suffix is the text after the last ``_`` of a token, such as ``father``
    in ``IS_E_00002_father``. Tokens without ``_`` have no suffix. A suffix that
    ``role_resolver`` does not know, including ``self``, adds nothing. IDs keep
    first-seen order without duplicates.

    >>> ids = {"father": 7, "mother": 8}
    >>> role_concept_ids("A_self, A_father, B_father, A_mother", ids.get)
    [7, 8]
    """
    concept_ids: list[int] = []
    for token in mentioned_tokens(mentioned):
        if "_" not in token:
            continue
        concept_id = role_resolver(token.rsplit("_", 1)[1].strip())
        if concept_id and concept_id not in concept_ids:
            concept_ids.append(concept_id)
    return concept_ids
