"""Shared record models for the import packages.

These classes are plain data with no project imports, so any module can import
them without creating a cycle. ``metadati.sheets`` fills them from workbooks, and
``api_client`` reads them when it builds API payloads.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any, Mapping


@dataclass(frozen=True)
class PersonRecord:
    """The identity, dates, and metadata of one person, as read from a source.

    ``metadati.people.get_or_create_person`` takes one of these to match or create
    a Person. ``birth_date_interval`` and ``death_date_interval`` are the
    ``(start, end)`` ISO dates that a possibly partial date stands for, and are
    used to decide whether two dates agree. ``attributes`` holds extra source
    values, such as ``ns_persecution_group``, as a read-only mapping. The record
    is frozen, so a function that corrects names returns a new record
    (``dataclasses.replace``). ``from_mapping`` converts the person dict of a
    ``MetadatiRecord`` and rejects keys that are not fields.
    """

    given_name: str | None = None
    family_name: str | None = None
    previous_given_name: str | None = None
    previous_family_name: str | None = None
    gender: str | None = None
    birth_date: str | None = None
    birth_date_interval: tuple[str, str] | None = None
    death_date: str | None = None
    death_date_interval: tuple[str, str] | None = None
    education: str | None = None
    occupation_at_emigration: str | None = None
    occupation_at_source: str | None = None
    residence_at_source: str | None = None
    attributes: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "attributes", MappingProxyType(dict(self.attributes)))

    @classmethod
    def from_mapping(cls, data: Mapping[str, Any]) -> PersonRecord:
        """Build a record from a person dict; raise TypeError on an unknown key."""
        return cls(**data)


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
