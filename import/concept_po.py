"""Read and write the gettext PO catalogs for Concept translations.

``concept_translations`` re-exports these names, so the export and import
commands keep one import point. The PO files use the English label as the
stable ``msgid`` and ``concept:<id>`` as ``msgctxt``; the context is what lets
import map a translated string back to the correct database row even when
labels are duplicated or edited. Nothing here touches the database or the
network.
"""

from __future__ import annotations

import ast
import json
import re
from dataclasses import dataclass
from pathlib import Path


class ConceptTranslationError(RuntimeError):
    """Signal a fail-closed catalog or database condition.

    Translation data is shared application state, so malformed PO syntax,
    incomplete catalogs, and unknown concept IDs should stop the operation
    before any database rows are changed. The PO parser, catalog checks,
    bootstrap, and translation helpers raise it. The command-line entry
    points do not catch it, so a failure ends the run with a non-zero exit.
    """


@dataclass(frozen=True)
class CatalogEntry:
    """One concept's entry in a PO catalog.

    ``msgid`` is the English label that identifies the entry in gettext, and
    ``msgstr`` is the translation for the catalog's language. The entry is
    frozen, so it cannot change after it is parsed or built.
    """

    msgid: str
    msgstr: str


def _po_value(value: str) -> str:
    """Return ``value`` as one double-quoted PO string literal.

    ``json.dumps`` keeps umlauts and other Unicode readable in the catalog
    while escaping quotes, backslashes, and newlines. The escapes are the ones
    ``_decode_po_value`` reads back with ``ast.literal_eval``, so writing and
    parsing stay symmetric.
    """
    return json.dumps(value, ensure_ascii=False)


def _po_field(name: str, value: str) -> list[str]:
    """Format a PO field, using continuation lines when a value contains newlines.

    A value that contains newlines is written as an empty first string followed
    by one quoted fragment per source line, the layout gettext tools use for
    multi-line strings. That keeps such labels readable and easy to review in
    diffs. Returns the field as a list of lines.
    """
    if "\n" not in value:
        return [f"{name} {_po_value(value)}"]
    lines = [f'{name} ""']
    for line in value.splitlines(keepends=True):
        lines.append(_po_value(line))
    return lines


def _decode_po_value(value: str) -> str:
    """Decode one quoted PO fragment, either after a keyword or on its own line.

    ``ast.literal_eval`` accepts only Python literals, so reading a catalog
    cannot execute code. Raises ``ConceptTranslationError`` when the text is
    not a string literal.
    """
    try:
        decoded = ast.literal_eval(value)
    except (SyntaxError, ValueError) as error:
        raise ConceptTranslationError(f"Invalid PO string: {value}") from error
    if not isinstance(decoded, str):
        raise ConceptTranslationError(f"PO value is not a string: {value}")
    return decoded


def parse_po(path: Path) -> dict[int, CatalogEntry]:
    """Read the concept entries from a generated PO catalog.

    The parser accepts only the small PO shape that ``write_po`` produces, so
    import never has to interpret arbitrary gettext files. Comments, the
    header, and entries without a ``concept:`` context are skipped. An
    unsupported line, a non-integer concept suffix, or a duplicate ID raises
    ``ConceptTranslationError`` so an import cannot target the wrong rows.
    Returns a dict from concept ID to ``CatalogEntry``.
    """
    entries: dict[int, CatalogEntry] = {}
    current: dict[str, str] = {}
    active_field: str | None = None

    def flush() -> None:
        """Store the entry collected so far under its concept ID, then reset it.

        Blank lines and end of file close an entry. Entries without a
        ``concept:`` context are dropped, and bad or repeated IDs raise
        ``ConceptTranslationError``.
        """
        nonlocal current
        context = current.get("msgctxt", "")
        if context.startswith("concept:"):
            try:
                concept_id = int(context.removeprefix("concept:"))
            except ValueError as error:
                raise ConceptTranslationError(
                    f"Invalid concept context in {path}: {context}"
                ) from error
            if concept_id in entries:
                raise ConceptTranslationError(
                    f"Duplicate concept {concept_id} in {path}"
                )
            entries[concept_id] = CatalogEntry(
                msgid=current.get("msgid", ""), msgstr=current.get("msgstr", "")
            )
        current = {}

    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line:
            flush()
            active_field = None
            continue
        if line.startswith("#"):
            continue
        matched = re.match(r"(msgctxt|msgid|msgstr) (.+)$", line)
        if matched:
            active_field = matched.group(1)
            current[active_field] = _decode_po_value(matched.group(2))
            continue
        if line.startswith('"') and active_field:
            current[active_field] += _decode_po_value(line)
            continue
        raise ConceptTranslationError(f"Unsupported PO line in {path}: {raw_line}")
    flush()
    return entries


def _catalog_header(language: str) -> list[str]:
    """Build deterministic gettext metadata for one supported language.

    gettext tools expect a header that declares the charset and plural rules,
    so every catalog carries one. The timestamps are fixed rather than read
    from the clock, which keeps repeated exports identical when the database
    has not changed. ``parse_po`` skips this entry because it has no
    ``concept:`` context. Returns the header as PO lines.
    """
    language_names = {"en": "English", "de": "German", "it": "Italian"}
    plural_forms = {
        "en": "nplurals=2; plural=(n != 1);",
        "de": "nplurals=2; plural=(n != 1);",
        "it": "nplurals=2; plural=(n != 1);",
    }
    metadata = [
        "Project-Id-Version: memorymap-toolkit-concepts\n",
        "Report-Msgid-Bugs-To: \n",
        "POT-Creation-Date: 2026-10-07 00:00+0000\n",
        "PO-Revision-Date: 2026-10-07 00:00+0000\n",
        "Last-Translator: \n",
        "Language-Team: " + language_names[language] + "\n",
        "Language: " + language + "\n",
        "MIME-Version: 1.0\n",
        "Content-Type: text/plain; charset=UTF-8\n",
        "Content-Transfer-Encoding: 8bit\n",
        "Plural-Forms: " + plural_forms[language] + "\n",
    ]
    lines = ['msgid ""', 'msgstr ""']
    lines.extend(_po_value(value) for value in metadata)
    return lines


def write_po(path: Path, language: str, entries: dict[int, CatalogEntry]) -> None:
    """Write an ID-stable PO catalog for one language.

    Entries are sorted by Concept ID to keep diffs reviewable and to make
    repeated exports deterministic. The parent directory is created here so a
    fresh checkout or a custom output root works. Any existing file is
    overwritten, as UTF-8. The function does not check completeness;
    ``bootstrap_catalogs`` does that before export calls it.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = _catalog_header(language)
    for concept_id in sorted(entries):
        entry = entries[concept_id]
        lines.extend(
            [
                "",
                f'msgctxt "concept:{concept_id}"',
                *_po_field("msgid", entry.msgid),
                *_po_field("msgstr", entry.msgstr),
            ]
        )
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
