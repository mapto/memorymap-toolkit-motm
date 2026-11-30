"""Parsing and generic checks of the reviewed synonym JSON files.

The classes here hold the parsed entries, and the functions report problems that
the production loaders hide: repeated keys, wrong types, stray spaces, and
sources that normalize to one key. ``synonym_readers`` applies them to the two
synonym files.
"""

from __future__ import annotations

import json
import re
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Sequence

from locations import taxonomy_label_key
from person_taxonomy import person_taxonomy_key
from validate.report import ERROR, SYNONYMS, WARNING, Report


@dataclass(frozen=True)
class SynonymPair:
    """One source-to-target entry of a synonym section."""

    source: str
    target: str


@dataclass(frozen=True)
class LocationSynonyms:
    """Parsed entries of data/location_taxonomy_synonyms.json.

    ``read_location_synonyms`` fills this from the reviewed JSON. The checks use
    it instead of the production loader in ``locations.synonyms``, so that
    problems the loader hides, such as repeated keys, can be reported. ``aliases``
    maps a source place to a GO label, ``parents`` maps a supplemental place to
    its parent hint, and ``excluded`` and ``reviewed`` list terms left unmapped.
    """

    aliases: list[SynonymPair]
    parents: list[SynonymPair]
    excluded: list[str]
    reviewed: list[str]

    def alias_map(self) -> dict[str, str]:
        """Alias targets keyed by normalized source label."""
        return {taxonomy_label_key(pair.source): pair.target for pair in self.aliases}

    def parent_map(self) -> dict[str, str]:
        """Canonical parents keyed by normalized child label."""
        return {taxonomy_label_key(pair.source): pair.target for pair in self.parents}


@dataclass(frozen=True)
class PersonSynonyms:
    """Parsed entries of data/person_taxonomy_synonyms.json.

    ``read_person_synonyms`` fills this from the reviewed JSON, for the same
    reason as ``LocationSynonyms``. ``aliases`` maps a spelling to a
    ``Surname, Given`` target.
    """

    aliases: list[SynonymPair]

    def alias_target_keys(self) -> set[str]:
        """Normalized keys of all alias targets: the names a relative may link to."""
        return {person_taxonomy_key(pair.target) for pair in self.aliases}


def load_strict_json(path: Path, report: Report) -> dict[str, Any] | None:
    """Parse a synonym file and report duplicate keys, which json.loads would hide.

    ``json.loads`` silently keeps the last value of a repeated key, and the
    production loaders use the same parser, so each repeated key is reported as an
    ERROR here. Returns the parsed object, or None after an ERROR when the file
    cannot be read, is not valid JSON, or is not a JSON object.
    """
    duplicates: list[str] = []

    def keep_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        """Build one JSON object from key pairs and note each repeated key.

        Repeated keys are appended to the enclosing ``duplicates`` list. As in
        ``json.loads``, the last value still wins.
        """
        result: dict[str, Any] = {}
        for key, value in pairs:
            if key in result:
                duplicates.append(key)
            result[key] = value
        return result

    try:
        data = json.loads(
            path.read_text(encoding="utf-8"), object_pairs_hook=keep_pairs
        )
    except (OSError, json.JSONDecodeError) as exc:
        report.add(ERROR, SYNONYMS, f"{path.name} cannot be read as JSON: {exc}")
        return None
    for key in dict.fromkeys(duplicates):
        report.add(
            ERROR,
            SYNONYMS,
            f"{path.name}: key {key!r} is defined more than once; only the last value is used",
        )
    if not isinstance(data, dict):
        report.add(ERROR, SYNONYMS, f"{path.name}: the top level must be a JSON object")
        return None
    return data


def pairs_of(
    section: object, file_name: str, key: str, report: Report
) -> list[SynonymPair]:
    """Return an object section as SynonymPair entries with string values.

    A section that is not a JSON object is an ERROR, and the result is empty. A
    value that is not a string is an ERROR and is skipped, so one bad entry does
    not hide the others. ``file_name`` and ``key`` only label the messages.
    """
    if not isinstance(section, dict):
        report.add(
            ERROR, SYNONYMS, f"{file_name}: section {key!r} must be a JSON object"
        )
        return []
    pairs: list[SynonymPair] = []
    for source, target in section.items():
        if isinstance(target, str):
            pairs.append(SynonymPair(str(source), target))
        else:
            report.add(
                ERROR,
                SYNONYMS,
                f"{file_name}: {key!r} value for {source!r} must be a string",
            )
    return pairs


def items_of(section: object, file_name: str, key: str, report: Report) -> list[str]:
    """Return an array section as strings.

    A section that is not a JSON array of strings is an ERROR, and the result is
    empty, so the other sections are still checked.
    """
    if not isinstance(section, list) or not all(
        isinstance(item, str) for item in section
    ):
        report.add(
            ERROR,
            SYNONYMS,
            f"{file_name}: section {key!r} must be a JSON array of strings",
        )
        return []
    return list(section)


def text_problems(text: str, *, punctuation: bool) -> list[str]:
    """Return the spacing and punctuation problems in one synonym string.

    Leading or trailing spaces and double spaces are always checked. Trailing
    punctuation is checked only when ``punctuation`` is true, which is the case
    for alias and parent entries. A stray comma or colon at the end of a location
    target stops it from matching its GO label, because taxonomy keys fold only
    case, dashes, and spaces.
    """
    problems: list[str] = []
    if text != text.strip():
        problems.append("leading or trailing spaces")
    if "  " in text:
        problems.append("double spaces")
    if punctuation and re.search(r"[,;:]$", text.strip()):
        problems.append("trailing punctuation")
    return problems


def check_text(
    report: Report, file_name: str, role: str, text: str, *, punctuation: bool
) -> None:
    for problem in text_problems(text, punctuation=punctuation):
        report.add(WARNING, SYNONYMS, f"{file_name}: {role} {text!r} has {problem}")


def report_collisions(
    report: Report,
    file_name: str,
    pairs: Sequence[SynonymPair],
    normalize: Callable[[str], str],
) -> None:
    """Flag sources that normalize to one key; conflicting targets are errors.

    Sources are grouped by their normalized key. Targets that still differ after
    normalization are an ERROR. The location loader silently keeps the last value,
    and the person loader raises PersonTaxonomyError. Identical targets are a
    WARNING, because they are redundant.
    """
    groups: defaultdict[str, list[SynonymPair]] = defaultdict(list)
    for pair in pairs:
        groups[normalize(pair.source)].append(pair)
    for key, members in groups.items():
        if len(members) < 2:
            continue
        conflicting = len({normalize(pair.target) for pair in members}) > 1
        severity = ERROR if conflicting else WARNING
        kind = "conflicting" if conflicting else "identical"
        listing = "; ".join(f"{pair.source!r} -> {pair.target!r}" for pair in members)
        report.add(
            severity,
            SYNONYMS,
            f"{file_name}: sources normalize to {key!r} with {kind} targets: {listing}",
        )
