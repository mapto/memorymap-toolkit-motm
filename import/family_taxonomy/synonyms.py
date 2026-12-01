"""Loading the reviewed family synonym table.

``data/family_taxonomy_synonyms.json`` records, after manual review, which source
spellings, metadata relation labels, and belege role suffixes mean which family
role, and under which parent each supplemental role is created. Validation is
strict on purpose: a bad entry stops the import with a message that names it,
rather than being dropped silently, which would leave a spelling unmatched.

Parsing is cached per resolved path, so a change to the JSON is not seen by a
process that has already loaded it. Tests pass a temporary file path instead of
the repository copy.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from types import MappingProxyType

from family_taxonomy.keys import family_role_key
from family_taxonomy.model import FamilyTaxonomyError, FamilyTaxonomySynonyms

FAMILY_TAXONOMY_SYNONYMS_PATH = (
    Path(__file__).resolve().parents[2] / "data" / "family_taxonomy_synonyms.json"
)

SECTIONS = ("aliases", "metadata_relations", "role_suffixes", "canonical_parents")


def _clean(value) -> str:
    return " ".join(str(value or "").split())


def _keyed_section(data: dict, section: str, key_of) -> dict[str, str]:
    """Return one ``source -> target`` section with normalized source keys.

    Entries need a non-empty source and target. Two entries that map one source
    to different targets raise ``FamilyTaxonomyError``.
    """
    entries = data.get(section, {})
    if not isinstance(entries, dict):
        raise FamilyTaxonomyError(
            f"Family synonym section {section!r} must be an object"
        )
    result: dict[str, str] = {}
    for source, target in entries.items():
        source_key = key_of(source)
        target_label = _clean(target)
        if not source_key or not target_label:
            raise FamilyTaxonomyError(
                f"Family synonym entries need non-empty source and target: "
                f"{section}[{source!r}]"
            )
        previous = result.get(source_key)
        if previous and family_role_key(previous) != family_role_key(target_label):
            raise FamilyTaxonomyError(
                f"Conflicting family {section} for {source!r}: "
                f"{previous!r} and {target_label!r}"
            )
        result[source_key] = target_label
    return result


@lru_cache(maxsize=8)
def _read_family_taxonomy_synonyms(path: str) -> FamilyTaxonomySynonyms:
    """Parse and validate one synonym JSON file, caching the result by path.

    The file must hold a JSON object with only the known sections. Sources of
    ``aliases`` and ``metadata_relations`` are normalized with
    ``family_role_key``, and ``role_suffixes`` sources are casefolded.
    ``canonical_parents`` keeps its labels as written. Invalid entries raise
    ``FamilyTaxonomyError`` naming the entry, and malformed JSON raises
    ``json.JSONDecodeError``. Failed calls are not cached.
    """
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise FamilyTaxonomyError("Family taxonomy synonym data must be a JSON object")
    unknown = sorted(set(data) - set(SECTIONS))
    if unknown:
        raise FamilyTaxonomyError(f"Unknown family synonym section(s): {unknown}")

    aliases = _keyed_section(data, "aliases", family_role_key)
    relations = _keyed_section(data, "metadata_relations", family_role_key)
    suffixes = _keyed_section(data, "role_suffixes", lambda s: _clean(s).casefold())
    parents = {
        _clean(label): _clean(parent)
        for label, parent in data.get("canonical_parents", {}).items()
    }
    if any(not label or not parent for label, parent in parents.items()):
        raise FamilyTaxonomyError("Canonical parent entries need a label and a parent")
    return FamilyTaxonomySynonyms(
        aliases=MappingProxyType(aliases),
        metadata_relations=MappingProxyType(relations),
        role_suffixes=MappingProxyType(suffixes),
        canonical_parents=MappingProxyType(parents),
    )


def load_family_taxonomy_synonyms(path=None) -> FamilyTaxonomySynonyms:
    """Load the reviewed family aliases, relation labels, suffixes, and parents."""
    source_path = Path(path or FAMILY_TAXONOMY_SYNONYMS_PATH).resolve()
    return _read_family_taxonomy_synonyms(str(source_path))
