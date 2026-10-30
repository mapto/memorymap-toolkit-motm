"""Loading the reviewed metadati person field labels.

``data/metadati_person_fields.json`` maps the German row labels of a metadati
person sheet to Person fields. The ``plain`` section stores the cell value as
written. The ``cleaned`` section stores the value after ``clean_metadata_value``.
``metadati.sheets`` reads both maps when it is imported.

Validation is strict on purpose: a missing section, an unknown section, or an
entry without a field name raises ``MetadatiFieldLabelError`` naming the problem,
so a bad edit cannot silently drop a field from the import.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from functools import lru_cache
from pathlib import Path
from types import MappingProxyType

PERSON_FIELD_LABELS_PATH = (
    Path(__file__).resolve().parents[2] / "data" / "metadati_person_fields.json"
)

SECTIONS = ("plain", "cleaned")


class MetadatiFieldLabelError(ValueError):
    """Raised when the person field label file is malformed."""


@lru_cache(maxsize=8)
def _read_person_field_labels(path: str) -> tuple[Mapping[str, str], Mapping[str, str]]:
    """Parse and validate one label JSON file, caching the result by path.

    Returns the ``plain`` and ``cleaned`` maps, in that order. Failed calls are
    not cached, so a corrected file is read on the next call.
    """
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise MetadatiFieldLabelError(f"{path}: the top level must be a JSON object")

    unknown = sorted(set(data) - set(SECTIONS))
    if unknown:
        raise MetadatiFieldLabelError(
            f"{path}: unknown section(s) {', '.join(unknown)}"
        )

    maps: list[Mapping[str, str]] = []
    for section in SECTIONS:
        labels = data.get(section)
        if not isinstance(labels, dict):
            raise MetadatiFieldLabelError(
                f"{path}: section {section!r} must be a JSON object"
            )
        for label, field in labels.items():
            if not label.strip() or not isinstance(field, str) or not field.strip():
                raise MetadatiFieldLabelError(
                    f"{path}: {section} entry {label!r} needs a non-empty label "
                    "and field name"
                )
        maps.append(MappingProxyType(dict(labels)))
    return maps[0], maps[1]


def person_field_labels(path=None) -> tuple[Mapping[str, str], Mapping[str, str]]:
    """Return ``(plain, cleaned)`` label maps from the reviewed JSON file.

    ``path`` defaults to ``PERSON_FIELD_LABELS_PATH``. Tests pass a temporary file.
    """
    source_path = Path(path or PERSON_FIELD_LABELS_PATH).resolve()
    return _read_person_field_labels(str(source_path))
