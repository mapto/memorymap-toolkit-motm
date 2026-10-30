"""Shared record models for the import packages.

These classes are plain data with no project imports, so any module can import
them without creating a cycle. ``metadati.sheets`` fills them from workbooks, and
``api_client`` reads them when it builds API payloads.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class Interview:
    """One source interview of a person, filled in as its rows are read.

    The fields are ``type``, ``place``, ``date``, ``interviewer``, ``archive_id``,
    and ``url``. The class is mutable because the rows arrive one field at a time.
    The record returned by ``read_person_record`` holds these objects.
    """

    type: str | None = None
    place: str | None = None
    date: str | None = None
    interviewer: str | None = None
    archive_id: str | None = None
    url: str | None = None


@dataclass(frozen=True)
class MetadatiRecord:
    """One parsed metadati workbook: the main person and their related records.

    ``person`` holds the person fields and ``birth_place`` the birth place with its
    coordinates, Wikidata ID, and regions. ``interviews`` lists the ``Interview``
    records and ``family`` the relatives' rows from the "Familie" sheet.
    """

    identifier: str | None = None
    person: dict[str, Any] = field(default_factory=dict)
    birth_place: dict[str, Any] = field(default_factory=dict)
    interviews: list[Interview] = field(default_factory=list)
    family: list[dict[str, Any]] = field(default_factory=list)
