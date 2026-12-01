"""Tests for the frozen ``PersonRecord`` and its use in person matching."""

import dataclasses

import pytest

import metadati.people
from models import PersonRecord


def test_person_record_defaults_are_empty():
    record = PersonRecord()

    assert record.given_name is None
    assert record.birth_date_interval is None
    assert dict(record.attributes) == {}


def test_person_record_is_frozen():
    record = PersonRecord(given_name="Josef")

    with pytest.raises(dataclasses.FrozenInstanceError):
        record.given_name = "Other"  # ty: ignore[invalid-assignment]


def test_person_record_attributes_are_read_only_and_copied():
    source = {"ns_persecution_group": "Jewish"}
    record = PersonRecord(attributes=source)
    source["ns_persecution_group"] = "changed"

    assert record.attributes["ns_persecution_group"] == "Jewish"
    with pytest.raises(TypeError):
        record.attributes["x"] = 1  # ty: ignore[invalid-assignment]


def test_from_mapping_reads_the_parsed_person_dict():
    record = PersonRecord.from_mapping(
        {
            "given_name": "Josef",
            "family_name": "Stern",
            "birth_date": "1900-01-01",
            "birth_date_interval": ("1900-01-01", "1900-12-31"),
            "attributes": {"ns_persecution_group": "Jewish"},
        }
    )

    assert record.given_name == "Josef"
    assert record.birth_date_interval == ("1900-01-01", "1900-12-31")
    assert record.death_date is None
    assert record.attributes["ns_persecution_group"] == "Jewish"


def test_from_mapping_rejects_unknown_keys():
    with pytest.raises(TypeError):
        PersonRecord.from_mapping({"given_nam": "Josef"})


def test_resolve_person_names_returns_a_new_record_and_keeps_the_input(monkeypatch):
    class Canonical:
        given_name = "Johanna"
        family_name = "Kaminka"

    monkeypatch.setattr(
        metadati.people, "canonical_person_name", lambda given, family: Canonical()
    )
    source = PersonRecord(given_name="Hanna", family_name="Stern")

    resolved, given_name, family_name = metadati.people._resolve_person_names(source)

    assert (given_name, family_name) == ("Johanna", "Kaminka")
    assert resolved is not source
    assert resolved.given_name == "Johanna"
    assert resolved.previous_given_name == "Hanna"
    assert resolved.previous_family_name == "Stern"
    assert source.given_name == "Hanna"
    assert source.previous_given_name is None


def test_resolve_person_names_returns_the_same_record_when_unchanged(monkeypatch):
    monkeypatch.setattr(
        metadati.people, "canonical_person_name", lambda given, family: None
    )
    source = PersonRecord(given_name="Josef", family_name="Stern")

    resolved, _, _ = metadati.people._resolve_person_names(source)

    assert resolved is source
