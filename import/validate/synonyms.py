"""Parsing and generic checks of the reviewed synonym JSON files.

The classes here hold the parsed entries, and the functions report problems that
the production loaders hide: repeated keys, wrong types, stray spaces, and
sources that normalize to one key. ``synonym_readers`` applies them to the two
synonym files. Every finding names the file and the line of the entry, found with
``key_lines`` and ``key_location``.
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

PROBLEM_CODES = {
    "leading or trailing spaces": "SYN-OUTER-SPACES",
    "double spaces": "SYN-DOUBLE-SPACES",
    "trailing punctuation": "SYN-TRAILING-PUNCTUATION",
}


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


def _lines_of(path: Path) -> list[str]:
    """Return the lines of a file, or none when it cannot be read."""
    try:
        return path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []


def _names_key(line: str, quoted: str) -> bool:
    """Tell whether a JSON line holds ``quoted`` as an object key or an array item."""
    text = line.strip()
    return text.startswith(f"{quoted}:") or text in (quoted, f"{quoted},")


def key_lines(path: Path, key: str, anchor: str | None = None) -> list[int]:
    """Return the 1-based lines on which ``key`` is a JSON key or array item.

    The lines are found by text, since ``json.loads`` keeps no positions. Without
    ``anchor``, every line that names the key is returned, which lists all the
    definitions of a repeated key. With ``anchor``, the search starts at the first
    line that names the anchor, and only the first match after it is returned, so
    the same key in an earlier section is not confused with the one that belongs to
    the anchor. The result is empty when nothing matches.
    """
    lines = _lines_of(path)
    quoted = json.dumps(key, ensure_ascii=False)
    start = 0
    if anchor is not None:
        quoted_anchor = json.dumps(anchor, ensure_ascii=False)
        found = next(
            (i for i, line in enumerate(lines) if _names_key(line, quoted_anchor)),
            None,
        )
        if found is None:
            return []
        start = found + 1
    matches = [i + 1 for i in range(start, len(lines)) if _names_key(lines[i], quoted)]
    return matches[:1] if anchor is not None else matches


def key_location(
    path: Path, section: str, key: str, anchor: str | None = None
) -> str:
    """Return ``file line N, section[key]`` for an entry, or without the line.

    ``section`` is the name of the section as the reader displays it. ``anchor``
    is the JSON key that opens the section when that differs from ``section``; it
    defaults to ``section``. Without a match the line is left out, for example when
    the file writes the key with escape sequences.
    """
    lines = key_lines(path, key, section if anchor is None else anchor)
    line = f" line {lines[0]}" if lines else ""
    return f"{path.name}{line}, {section}[{key!r}]"


def load_strict_json(path: Path, report: Report) -> dict[str, Any] | None:
    """Parse a synonym file and report duplicate keys, which json.loads would hide.

    ``json.loads`` silently keeps the last value of a repeated key, and the
    production loaders use the same parser, so each repeated key is reported as an
    ERROR here, with the line of every definition. Returns the parsed object, or
    None after an ERROR when the file cannot be read, is not valid JSON, or is not
    a JSON object.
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
        line = getattr(exc, "lineno", None)
        report.add(
            ERROR,
            SYNONYMS,
            "SYN-JSON-INVALID",
            f"cannot be read as JSON: {exc}",
            value=path.name,
            where=f"{path.name} line {line}" if line else path.name,
        )
        return None
    for key in dict.fromkeys(duplicates):
        report.add(
            ERROR,
            SYNONYMS,
            "SYN-DUPLICATE-KEY",
            "the key is defined more than once; only the last value is used",
            value=key,
            uses=[f"{path.name} line {n}" for n in key_lines(path, key)],
        )
    if not isinstance(data, dict):
        report.add(
            ERROR,
            SYNONYMS,
            "SYN-NOT-OBJECT",
            "the top level must be a JSON object",
            value=path.name,
        )
        return None
    return data


def pairs_of(
    section: object, path: Path, key: str, report: Report, anchor: str | None = None
) -> list[SynonymPair]:
    """Return an object section as SynonymPair entries with string values.

    A section that is not a JSON object is an ERROR, and the result is empty. A
    value that is not a string is an ERROR and is skipped, so one bad entry does
    not hide the others. ``key`` names the section in findings, and ``anchor`` is
    the JSON key that opens it when that differs from ``key``.
    """
    if not isinstance(section, dict):
        report.add(
            ERROR,
            SYNONYMS,
            "SYN-SECTION-TYPE",
            "the section must be a JSON object",
            value=key,
            where=path.name,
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
                "SYN-VALUE-TYPE",
                "the value must be a string",
                value=str(source),
                where=key_location(path, key, str(source), anchor),
            )
    return pairs


def items_of(section: object, path: Path, key: str, report: Report) -> list[str]:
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
            "SYN-SECTION-TYPE",
            "the section must be a JSON array of strings",
            value=key,
            where=path.name,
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
    report: Report,
    where: str,
    role: str,
    text: str,
    *,
    punctuation: bool,
) -> None:
    """Warn about spacing or punctuation problems in ``text``.

    ``where`` is the location of the entry, from ``key_location``, and ``role``
    says which part of the entry the text is (key, target, or entry).
    """
    for problem in text_problems(text, punctuation=punctuation):
        report.add(
            WARNING,
            SYNONYMS,
            PROBLEM_CODES[problem],
            f"the {role} has {problem}",
            value=text,
            where=where,
        )


def report_collisions(
    report: Report,
    path: Path,
    section: str,
    pairs: Sequence[SynonymPair],
    normalize: Callable[[str], str],
) -> None:
    """Flag sources that normalize to one key; conflicting targets are errors.

    Sources are grouped by their normalized key. Targets that still differ after
    normalization are an ERROR. The location loader silently keeps the last value,
    and the person loader raises PersonTaxonomyError. Identical targets are a
    WARNING, because they are redundant. The finding lists the line of every
    colliding source.
    """
    groups: defaultdict[str, list[SynonymPair]] = defaultdict(list)
    for pair in pairs:
        groups[normalize(pair.source)].append(pair)
    for key, members in groups.items():
        if len(members) < 2:
            continue
        conflicting = len({normalize(pair.target) for pair in members}) > 1
        listing = "; ".join(f"{pair.source!r} -> {pair.target!r}" for pair in members)
        report.add(
            ERROR if conflicting else WARNING,
            SYNONYMS,
            "SYN-COLLISION-CONFLICT" if conflicting else "SYN-COLLISION-IDENTICAL",
            f"sources normalize to one key with {'conflicting' if conflicting else 'identical'} targets: {listing}",
            value=key,
            uses=[key_location(path, section, pair.source) for pair in members],
        )
