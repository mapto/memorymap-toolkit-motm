"""Provide shared database and gettext helpers for Concept translation maintenance.

The executable entry points live in ``export_concept_translations.py`` and
``import_concept_translations.py``. Keeping the database access and
legacy-data repair rules here, with PO handling in ``concept_po.py``, gives both
commands the same identity and validation rules without coupling either command
to Django's application
startup. That matters because these scripts are also useful from the host
notebook environment, where the repository ``.env`` file is the configuration
source but Django is not necessarily installed.

The legacy database has Concept labels stored in the ``en`` Parler language
slot even though most labels are German. ``bootstrap_catalogs`` therefore has
an explicit repair mode: it infers the likely source language, keeps the
readable form of that label as the source value, reuses unambiguous entries
from supplied catalogs, and fills the remaining languages through the
translation service. Ordinary export remains strict so a later missing
translation cannot silently become a new machine-generated value. The PO
files use the English label as the stable ``msgid`` and ``concept:<id>`` as
``msgctxt``; the context is what lets import map a translated string back to
the correct database row even when labels are duplicated or edited.
"""

from __future__ import annotations

import html
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Mapping
from pathlib import Path
from types import MappingProxyType
from typing import Any

import psycopg2
from psycopg2.extensions import connection as PgConnection

from concept_po import CatalogEntry, ConceptTranslationError

LANGUAGES = ("en", "de", "it")
ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DOTENV = ROOT / ".env"
DEFAULT_LOCALE_ROOT = ROOT / "locale"
TRANSLATION_TABLE = "mmt_motm_concept_translation"

# Language code to concept ID to entry, for the fixed English, German, and Italian set.
Catalogs = dict[str, dict[int, CatalogEntry]]

CONCEPT_LABELS_PATH = ROOT / "data" / "concept_translation_labels.json"


def _load_concept_labels(
    path: Path = CONCEPT_LABELS_PATH,
) -> tuple[Mapping[str, str], Mapping[str, str], frozenset[str], frozenset[str]]:
    """Read the label tables used by the source-language heuristics.

    ``data/concept_translation_labels.json`` holds the German and English taxonomy
    codes, the English labels, and the German stop words. The file must contain
    exactly these four sections, and each has to hold strings only. A missing or
    extra section, or a non-string entry, raises ``ConceptTranslationError`` before
    any database work starts. Returns read-only maps for the two code tables and
    frozensets for the two word lists, in that order.
    """
    data = json.loads(path.read_text(encoding="utf-8"))
    sections = {
        "german_code_labels",
        "english_code_labels",
        "english_labels",
        "german_words",
    }
    if not isinstance(data, dict) or set(data) != sections:
        raise ConceptTranslationError(
            f"{path}: expected exactly the sections {sorted(sections)}"
        )

    def label_map(name: str) -> Mapping[str, str]:
        """Return one code table as a read-only map of strings."""
        value = data[name]
        if not isinstance(value, dict) or not all(
            isinstance(key, str) and isinstance(item, str)
            for key, item in value.items()
        ):
            raise ConceptTranslationError(
                f"{path}: section {name!r} must map strings to strings"
            )
        return MappingProxyType(dict(value))

    def word_set(name: str) -> frozenset[str]:
        """Return one word list as a frozen set of strings."""
        value = data[name]
        if not isinstance(value, list) or not all(
            isinstance(item, str) for item in value
        ):
            raise ConceptTranslationError(
                f"{path}: section {name!r} must be a list of strings"
            )
        return frozenset(value)

    return (
        label_map("german_code_labels"),
        label_map("english_code_labels"),
        word_set("english_labels"),
        word_set("german_words"),
    )


GERMAN_CODE_LABELS, ENGLISH_CODE_LABELS, ENGLISH_LABELS, GERMAN_WORDS = (
    _load_concept_labels()
)


def load_dotenv(path: Path) -> dict[str, str]:
    """Read the small ``KEY=value`` subset needed by these standalone scripts.

    A local parser avoids making Django or an additional dotenv package a
    prerequisite for export/import. It handles comments, optional ``export``
    prefixes, and simple quoted values, which covers the repository's
    ``.env`` file. Command-line overrides are applied later by
    ``database_connection``. A missing file yields an empty dict.
    """
    values: dict[str, str] = {}
    if not path.exists():
        return values
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].lstrip()
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        values[key.strip()] = value
    return values


def database_connection(
    dotenv_path: Path, overrides: dict[str, str] | None = None
) -> PgConnection:
    """Open a PostgreSQL connection from ``.env`` defaults and CLI overrides.

    The compose stack exposes different host/port pairs from inside and
    outside Docker (the README uses port 5433 from the host), so callers must
    be able to override connection details without editing ``.env``. Empty
    override values are ignored. Missing settings fall back to the
    ``memorymap`` database, the ``memorymapper`` user, and localhost port 5432.
    Direct psycopg2 access lets the utilities read and write the Parler table
    without booting the full web app. The caller owns the returned connection
    and should close it.
    """
    values = load_dotenv(dotenv_path)
    values.update({key: value for key, value in (overrides or {}).items() if value})
    return psycopg2.connect(
        dbname=values.get("DJANGO_DB_NAME", "memorymap"),
        user=values.get("DJANGO_DB_USER", "memorymapper"),
        password=values.get("DJANGO_DB_PASSWORD", ""),
        host=values.get("DJANGO_DB_HOST", "localhost"),
        port=values.get("DJANGO_DB_PORT", "5432"),
    )


def fetch_concepts(connection: PgConnection) -> dict[int, dict[str, str]]:
    """Return every Concept label grouped by database ID and language.

    The master ID is retained as the primary identity because labels are not
    unique and the old data has incorrect language codes. Reading all rows in
    one shape gives export and bootstrap the evidence needed to distinguish a
    complete catalog from the legacy all-``en`` state. Both command-line entry
    points start with this read-only query. The result maps each master ID to
    ``{language_code: label}``, with NULL labels as empty strings. An empty
    table raises ``ConceptTranslationError``.
    """
    with connection.cursor() as cursor:
        cursor.execute(
            f"""
            SELECT master_id, language_code, label
            FROM {TRANSLATION_TABLE}
            ORDER BY master_id, language_code
            """
        )
        concepts: dict[int, dict[str, str]] = {}
        for master_id, language_code, label in cursor.fetchall():
            concepts.setdefault(master_id, {})[language_code] = (label or "").strip()
    if not concepts:
        raise ConceptTranslationError("No concept translations were found.")
    return concepts


def infer_source_language(label: str) -> str:
    """Choose the likely source language for a legacy label.

    This is deliberately a conservative, explainable heuristic rather than a
    claim of perfect language detection. Known German and English taxonomy
    codes and labels are matched first, then German characters and stop words,
    then an underscore, which marks an English code. Anything still ambiguous
    defaults to German because the inspected legacy data is predominantly
    German. Returns ``"de"`` or ``"en"``. Only the opt-in bootstrap calls this.
    """
    normalized = label.strip()
    lowered = normalized.lower()
    if lowered in GERMAN_CODE_LABELS:
        return "de"
    if lowered in ENGLISH_CODE_LABELS or normalized in ENGLISH_LABELS:
        return "en"
    if any(character in normalized for character in "äöüÄÖÜß"):
        return "de"
    words = set(re.findall(r"[a-zA-ZäöüÄÖÜß]+", lowered))
    if words & GERMAN_WORDS:
        return "de"
    if "_" in normalized:
        return "en"
    return "de"


def canonical_source_label(label: str) -> str:
    """Normalize machine taxonomy codes into readable source labels.

    A few imported concepts are identifiers such as ``alte_heimat`` rather
    than prose. Mapping them to the readable form gives useful PO source
    strings, while the database concept ID stays the authoritative key. Other
    labels are returned stripped but otherwise unchanged. Only the legacy
    machine-translation path in ``bootstrap_catalogs`` calls this.
    """
    normalized = label.strip()
    lowered = normalized.lower()
    return GERMAN_CODE_LABELS.get(lowered, ENGLISH_CODE_LABELS.get(lowered, normalized))


def translate_text(text: str, source: str, target: str, delay: float = 0.15) -> str:
    """Translate one label through the public service used only for bootstrap.

    Only the explicit ``--machine-translate`` repair reaches this function, so
    ordinary import and export stay offline and deterministic. Text is returned
    unchanged when the languages match or the text is empty. Otherwise the
    function sends a GET request to the MyMemory API and sleeps for ``delay``
    seconds after each success. Failures are retried with exponential backoff,
    up to four attempts in total. After the last attempt it raises
    ``ConceptTranslationError``, so a partial translation is never returned.
    """
    if source == target or not text:
        return text
    query = urllib.parse.urlencode({"q": text, "langpair": f"{source}|{target}"})
    url = f"https://api.mymemory.translated.net/get?{query}"
    request = urllib.request.Request(
        url, headers={"User-Agent": "memorymap-toolkit/1.0"}
    )
    last_error = None
    for attempt in range(4):
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                payload = json.load(response)
            if payload.get("responseStatus") != 200:
                raise ConceptTranslationError(
                    f"Translation service rejected {source}->{target}: "
                    f"{payload.get('responseDetails', 'unknown error')}"
                )
            translated = html.unescape(
                payload.get("responseData", {}).get("translatedText", "")
            ).strip()
            if not translated or translated.upper().startswith("MYMEMORY WARNING"):
                raise ConceptTranslationError(f"Empty translation returned for: {text}")
            time.sleep(delay)
            return translated
        except (
            ConceptTranslationError,
            urllib.error.URLError,
            TimeoutError,
            json.JSONDecodeError,
        ) as error:
            last_error = error
            if attempt < 3:
                time.sleep(2**attempt)

    raise ConceptTranslationError(
        f"Translation request failed for {source}->{target}: {text}"
    ) from last_error


def reusable_translation_values(
    existing_catalogs: Catalogs | None, source_label: str, source_language: str
) -> dict[str, str] | None:
    """Reuse one unambiguous complete entry from an older PO catalog set.

    When ``bootstrap_catalogs`` runs with existing catalogs, a legacy label that
    already has reviewed text keeps that wording instead of going to the
    translation service. The source label is compared case-insensitively with
    the source-language ``msgstr``. Only concepts with non-empty en, de, and it
    entries and one shared msgid count as candidates. If the candidates disagree
    or there are none, this returns None so the caller translates instead of
    guessing. The function has no side effects.
    """
    if not existing_catalogs:
        return None

    candidates = []
    source_entries = existing_catalogs.get(source_language, {})
    for concept_id, source_entry in source_entries.items():
        if source_entry.msgstr.strip().casefold() != source_label.casefold():
            continue
        entries = {
            language: existing_catalogs.get(language, {}).get(concept_id)
            for language in LANGUAGES
        }
        complete_entries = {
            language: entry
            for language, entry in entries.items()
            if entry is not None and entry.msgstr.strip()
        }
        if len(complete_entries) != len(entries):
            continue
        if len({entry.msgid for entry in complete_entries.values()}) != 1:
            continue
        candidates.append(
            tuple(entry.msgstr.strip() for entry in complete_entries.values())
        )

    distinct_candidates = set(candidates)
    if len(distinct_candidates) != 1:
        return None
    return dict(zip(LANGUAGES, distinct_candidates.pop()))


def _values_from_legacy_row(
    existing: dict[str, str],
    existing_catalogs: Catalogs | None,
    translated: Callable[[str, str, str], str],
) -> dict[str, str]:
    """Return the language values for a legacy row whose only slot is ``en``.

    The label is read as the source language that ``infer_source_language``
    infers. An unambiguous entry in ``existing_catalogs`` is reused when one
    exists. Otherwise the source label is kept and each other language is
    requested through ``translated``.
    """
    source_label = canonical_source_label(existing["en"])
    source_language = infer_source_language(existing["en"])
    values = reusable_translation_values(
        existing_catalogs, source_label, source_language
    )
    if values is None:
        values = {source_language: source_label}
        for target in LANGUAGES:
            if target not in values:
                values[target] = translated(source_label, source_language, target)
    return values


def _values_from_existing_row(
    concept_id: int,
    existing: dict[str, str],
    use_machine_translation: bool,
    translated: Callable[[str, str, str], str],
) -> dict[str, str]:
    """Return the language values for a row that already has language slots.

    Without machine translation the stored values are returned unchanged, so
    missing languages are reported by the caller. With it, the German label, or
    the English label when there is no German one, is the source for each
    missing language.
    """
    values = {language: existing.get(language, "") for language in LANGUAGES}
    if not use_machine_translation:
        return values
    source_language = "de" if values.get("de") else "en"
    source_label = values.get(source_language, "")
    if not source_label:
        raise ConceptTranslationError(
            f"Concept {concept_id} has no source label to translate."
        )
    for target in LANGUAGES:
        if not values.get(target):
            values[target] = translated(source_label, source_language, target)
    return values


def bootstrap_catalogs(
    concepts: dict[int, dict[str, str]],
    use_machine_translation: bool,
    delay: float,
    existing_catalogs: Catalogs | None = None,
) -> Catalogs:
    """Build complete English, German, and Italian catalogs from DB rows.

    Without machine translation this is a strict completeness check, and a
    concept missing any language raises ``ConceptTranslationError``. With it
    enabled, legacy all-``en`` rows are reinterpreted with
    ``infer_source_language`` and existing values are kept. Legacy rows first
    try unambiguous entries in ``existing_catalogs``, and any language still
    missing is filled through ``translate_text``. A per-run cache sends each
    request once. The catalogs still need human review before import.

    Args:
        concepts: Rows from ``fetch_concepts``, keyed by concept ID.
        use_machine_translation: Enable the legacy repair path.
        delay: Seconds to pause after each successful translation request.
        existing_catalogs: Previously written catalogs to reuse, or None.

    Returns:
        ``{language: {concept_id: CatalogEntry}}``, where ``msgid`` is always
        the English label.
    """
    catalogs = {language: {} for language in LANGUAGES}
    cache: dict[tuple[str, str, str], str] = {}

    def translated(text: str, source: str, target: str) -> str:
        """Reuse identical translation requests within this export run.

        Concept labels are not unique, so the same text can recur across rows.
        The cache lives for one ``bootstrap_catalogs`` call, so each
        (text, source, target) request reaches ``translate_text`` at most once.
        """
        key = (text, source, target)
        if key not in cache:
            cache[key] = translate_text(text, source, target, delay)
        return cache[key]

    for concept_id, existing in sorted(concepts.items()):
        if use_machine_translation and set(existing) == {"en"}:
            values = _values_from_legacy_row(existing, existing_catalogs, translated)
        else:
            values = _values_from_existing_row(
                concept_id, existing, use_machine_translation, translated
            )

        if not all(values.get(language) for language in LANGUAGES):
            missing = [language for language in LANGUAGES if not values.get(language)]
            raise ConceptTranslationError(
                f"Concept {concept_id} is missing translations: {', '.join(missing)}"
            )
        english_label = values["en"]
        for language in LANGUAGES:
            catalogs[language][concept_id] = CatalogEntry(
                msgid=english_label, msgstr=values[language]
            )
    return catalogs


def connection_from_arguments(args: dict[str, Any]) -> PgConnection:
    """Adapt docpie's option mapping to the shared DB connection helper.

    Both command-line entry points pass their parsed options here. The
    ``--dotenv``, ``--host``, ``--port``, ``--database``, ``--user``, and
    ``--password`` options map onto ``database_connection``, and a missing
    ``--dotenv`` selects the repository ``.env`` file. Keeping this mapping in
    the shared module gives both commands the same fallback and override rules.
    Returns the open psycopg2 connection.
    """
    dotenv_value = args.get("--dotenv")
    overrides = {
        "DJANGO_DB_HOST": args.get("--host"),
        "DJANGO_DB_PORT": args.get("--port"),
        "DJANGO_DB_NAME": args.get("--database"),
        "DJANGO_DB_USER": args.get("--user"),
        "DJANGO_DB_PASSWORD": args.get("--password"),
    }
    dotenv_path = Path(dotenv_value) if dotenv_value else DEFAULT_DOTENV
    return database_connection(dotenv_path, overrides)
