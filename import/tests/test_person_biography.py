"""Tests for chronotopi biography extraction, source validation, and API writes."""

import json
from collections.abc import Mapping
from datetime import date
from typing import Any

import pandas as pd
import pytest
from openpyxl import Workbook

import person_biography as biography
from person_biography import importer, validate
from person_biography.places import _clean_place
from timespan import Timespan, parse_timespan


def _write_sources(tmp_path, *, main_birth="1924", main_place="Frankfurt an der Oder"):
    metadata_path = tmp_path / "metadati_test.xlsx"
    workbook = Workbook()
    person_sheet = workbook.active
    person_sheet.title = "Scheda individuale"
    person_sheet.append(["ID Sprecher", "P001"])
    person_sheet.append(["Vorname", "Ada"])
    person_sheet.append(["Nachname", "Subject"])
    person_sheet.append(["Geburtsdatum", main_birth])
    person_sheet.append(["Geburtsort", main_place])

    family_sheet = workbook.create_sheet("Familie")
    family_sheet.append(["Family"])
    family_sheet.append([None])
    family_sheet.append(
        [
            "ID_Sprecher",
            "Beziehung",
            "Vorname",
            "Nachname (geb.)",
            "Geburtsdatum",
            "Geburtsort",
            "Anmerkungen",
        ]
    )
    family_sheet.append(
        ["P001", "Mutter", "Johanna", "Kaminka", "17.5.1896–1923", "Lollar", ""]
    )
    family_sheet.append(
        [
            "P001",
            "Großmutter",
            "Auguste",
            "Rossmann",
            "22.5.1862–1942",
            "Wölfersheim",
            "",
        ]
    )
    workbook.save(metadata_path)

    synonyms_path = tmp_path / "person_taxonomy_synonyms.json"
    synonyms_path.write_text(
        json.dumps(
            {
                "aliases": {
                    "Johanna Stern": "Kaminka, Johanna",
                    "Auguste Stern": "Rossmann, Auguste",
                }
            }
        ),
        encoding="utf-8",
    )

    rows = [
        {
            "name": "Ada Subject",
            "source_workbook": "chronotopoi_test.xlsx",
            "event_label": "Geburt",
            "event_type": "birth",
            "date_start": "1924-10-30",
            "date_end": "1924-10-30",
            "date_label": "30.10.1924",
            "place_name": "Frankfurt an der Oder",
            "place_detail": "Altstadt 3",
        },
        {
            "name": "Ada Subject",
            "source_workbook": "chronotopoi_test.xlsx",
            "event_label": "Tod des Vaters",
            "event_type": "other (biographisch bedeutungsvolle Beziehungen)",
            "date_start": "1947-02-19",
            "date_end": "1947-02-19",
            "date_label": "19.02.1947",
            "place_name": "Tel Aviv",
        },
        {
            "name": "Johanna Stern",
            "source_workbook": "chronotopoi_test.xlsx",
            "event_label": "Geburt",
            "event_type": "birth",
            "date_start": "1896-05-17",
            "date_end": "1896-05-17",
            "date_label": "17.5.1896",
            "place_name": "Lollar",
        },
        {
            "name": "Johanna Stern",
            "source_workbook": "chronotopoi_test.xlsx",
            "event_label": "Tod",
            "event_type": "death",
            "date_start": "1923",
            "date_end": "1923",
            "date_label": "1923",
            "place_name": "Gießen",
        },
        {
            "name": "Auguste Stern",
            "source_workbook": "chronotopoi_test.xlsx",
            "event_label": "Geburt",
            "event_type": "birth",
            "date_start": "1862-05-22",
            "date_end": "1862-05-22",
            "date_label": "22/05/1862",
            "place_name": "Wölfersheim",
        },
        {
            "name": "Auguste Stern",
            "source_workbook": "chronotopoi_test.xlsx",
            "event_label": "Tod/Ermordung",
            "event_type": "murder",
            "date_start": "1942-09-26",
            "date_end": "1942-09-26",
            "date_label": "26/09/1942",
            "place_name": "Theresienstadt",
        },
    ]
    dataframe = pd.DataFrame(rows)
    overview = {
        "chronotopoi_test.xlsx": ["Ada Subject", "Johanna Stern", "Auguste Stern"]
    }
    return dataframe, overview, synonyms_path


def _build_plan(tmp_path, **source_options):
    dataframe, overview, synonyms_path = _write_sources(tmp_path, **source_options)
    return biography.build_person_biography_plan(
        overview, dataframe, tmp_path, synonyms_path=synonyms_path
    )


def _find_biography(plan, name):
    return next(item for item in plan.values() if item.person_name == name)


def test_build_plan_reconciles_main_and_family_metadata_at_available_precision(
    tmp_path,
):
    plan = _build_plan(tmp_path)

    ada = _find_biography(plan, "Ada Subject")
    assert ada.birth_date == "1924-10-30"
    assert ada.birth_place == "Frankfurt an der Oder (Altstadt 3)"
    assert ada.death_span is None

    johanna = _find_biography(plan, "Johanna Stern")
    assert johanna.birth_date == "1896-05-17"
    assert johanna.birth_place == "Lollar"
    assert johanna.death_span == Timespan(
        date(1923, 1, 1), date(1923, 12, 31), is_point=False
    )
    assert johanna.death_place == "Gießen"

    auguste = _find_biography(plan, "Auguste Stern")
    assert auguste.birth_date == "1862-05-22"
    assert auguste.death_date == "1942-09-26"
    assert auguste.death_place == "Theresienstadt"


def test_relative_death_event_is_not_assigned_to_the_sheet_protagonist():
    assert (
        biography._classify_biographical_event(
            {"event_label": "Tod des Vaters", "event_type": "death"}
        )
        is None
    )
    assert (
        biography._classify_biographical_event(
            {
                "event_label": "Geburtshaus Marktplatz 11",
                "event_type": "return_visit_transit",
            }
        )
        is None
    )


def test_murder_event_type_is_a_death_event():
    assert (
        biography._classify_biographical_event(
            {"event_label": "Tod/Ermordung", "event_type": "murder"}
        )
        == "death"
    )


def test_specific_event_type_is_not_a_death_because_its_label_mentions_a_death():
    assert (
        biography._classify_biographical_event(
            {
                "event_label": (
                    "Arbeit in der Rechtsanwaltskanzlei ihres Mannes "
                    "(auch nach dessen Tod)"
                ),
                "event_type": "work",
            }
        )
        is None
    )


def test_generic_other_event_type_is_classified_by_its_label():
    assert (
        biography._classify_biographical_event(
            {"event_label": "Tod in Treblinka", "event_type": "other (letters)"}
        )
        == "death"
    )


def test_work_event_mentioning_a_death_does_not_conflict_with_the_murder_place():
    rows = pd.DataFrame(
        [
            {
                "event_label": (
                    "Arbeit in der Rechtsanwaltskanzlei ihres Mannes "
                    "(auch nach dessen Tod)"
                ),
                "event_type": "work",
                "date_start": "?",
                "date_end": "1938",
                "date_label": "?-1938",
                "place_name": "Wien",
            },
            {
                "event_label": "Ermordung",
                "event_type": "murder",
                "date_start": "1942?",
                "date_end": "1942?",
                "date_label": "1942?",
                "place_name": "Treblinka?",
            },
        ]
    )
    conflicts: list[str] = []
    records: list[Mapping[str, Any]] = list(rows.to_dict("records"))

    facts = biography._collect_sheet_facts(
        "Gertrude Lion",
        "gertrude-lion",
        records,
        "chronotopoi_hoffer.xlsx / Gertrude Lion",
        conflicts,
    )

    assert conflicts == []
    assert facts.death_place == "Treblinka"


@pytest.mark.parametrize(
    ("cell", "expected"),
    [
        ("Treblinka?", "Treblinka"),
        ("Treblinka??", "Treblinka"),
        ("Wien ?", "Wien"),
        ("?", None),
        ("-", None),
        ("1942", None),
        ("Wien\nnotes", "Wien"),
    ],
)
def test_clean_place_reads_trailing_question_mark_as_uncertainty(cell, expected):
    assert _clean_place(cell) == expected


@pytest.mark.parametrize(
    ("date_label", "expected_end"),
    [
        ("1951", date(1951, 12, 31)),
        ("Januar 1934", date(1934, 1, 31)),
        ("01.01.1934", date(1934, 1, 1)),
    ],
)
def test_event_date_columns_retain_partial_precision_from_date_label(
    date_label, expected_end
):
    parsed = biography._event_date_span(
        {
            "date_start": "1951-01-01" if date_label == "1951" else "1934-01-01",
            "date_end": "1951-01-01" if date_label == "1951" else "1934-01-01",
            "date_label": date_label,
        }
    )

    assert parsed is not None
    assert parsed.end == expected_end


@pytest.mark.parametrize(
    ("left", "right", "expected"),
    [
        ("Sennfeld", "Sennfeld (Adelsheim)", True),
        ("Posen", "Posen/Poznan", True),
        ("Gießen", "Giessen", True),
        ("Gießen", "Jerusalem", False),
    ],
)
def test_place_comparison_normalizes_known_variants(left, right, expected):
    assert biography.place_names_equivalent(left, right) is expected


@pytest.mark.parametrize(
    ("main_birth", "main_place", "field"),
    [("1923", "Frankfurt an der Oder", "date"), ("1924", "Berlin", "place")],
)
def test_source_preflight_reports_metadata_conflicts(
    tmp_path, main_birth, main_place, field
):
    with pytest.raises(biography.PersonBiographyConflictError) as error:
        _build_plan(tmp_path, main_birth=main_birth, main_place=main_place)

    assert "Ada Subject" in str(error.value)
    assert f"{field}" in str(error.value)


def test_parse_span_handles_chronotopi_excel_date_spellings():
    assert _span_label(parse_timespan("1924.10.30")) == "1924-10-30"
    assert _span_label(parse_timespan("03.Juli 1880")) == "1880-07-03"
    assert _span_label(parse_timespan("1974.0")) == ("1974-01-01 through 1974-12-31")


def _span_label(span):
    if span.start == span.end:
        return span.start.isoformat()
    return f"{span.start.isoformat()} through {span.end.isoformat()}"


def test_api_import_sets_lifespan_and_birth_and_death_places(monkeypatch):
    biography_plan = {
        "ada subject": biography.PersonBiography(
            person_name="Ada Subject",
            identity_key="ada subject",
            birth_span=Timespan(date(1924, 10, 30)),
            birth_place="Frankfurt an der Oder",
            death_span=Timespan(date(2011, 4, 12)),
            death_place="Jerusalem",
        )
    }
    patches = []
    monkeypatch.setattr(importer, "get_person_id", lambda *_: 7)
    monkeypatch.setattr(
        importer,
        "api_get",
        lambda endpoint: {"id": 7, "lifespan": None} if endpoint == "persons/7" else {},
    )
    monkeypatch.setattr(
        importer, "get_or_create_timespan", lambda start, end: ("timespan", start, end)
    )
    monkeypatch.setattr(
        importer, "get_or_create_location", lambda place, **kwargs: f"location:{place}"
    )
    monkeypatch.setattr(
        importer,
        "api_patch",
        lambda endpoint, obj_id, payload: patches.append((endpoint, obj_id, payload)),
    )

    result = biography.import_person_biographies(biography_plan)

    assert result == [7]
    assert patches == [
        (
            "persons",
            7,
            {
                "lifespan": ("timespan", "1924-10-30", "2011-04-12"),
                "birth_place": "location:Frankfurt an der Oder",
                "death_place": "location:Jerusalem",
            },
        )
    ]


def test_existing_person_conflict_is_rejected_before_patch(monkeypatch):
    plan = {
        "ada subject": biography.PersonBiography(
            person_name="Ada Subject",
            identity_key="ada subject",
            birth_span=Timespan(date(1924, 10, 30)),
        )
    }
    monkeypatch.setattr(
        validate,
        "api_get",
        lambda endpoint: (
            [{"id": 7, "given_name": "Ada", "family_name": "Subject", "lifespan": 3}]
            if endpoint == "persons"
            else [{"id": 3, "start": "1923-01-01", "end": None}]
            if endpoint == "timespans"
            else {}
        ),
    )
    monkeypatch.setattr(
        importer, "api_patch", lambda *args: pytest.fail("preflight must not write")
    )

    with pytest.raises(biography.PersonBiographyConflictError, match="birth date"):
        biography.validate_existing_person_biographies(plan)


def test_birth_and_death_dates_are_none_when_span_has_no_start():
    record = biography.PersonBiography(
        person_name="Ada Subject",
        identity_key="ada subject",
        birth_span=Timespan(),
        death_span=Timespan(),
    )

    assert record.birth_date is None
    assert record.death_date is None


def test_birth_and_death_dates_use_span_start():
    record = biography.PersonBiography(
        person_name="Ada Subject",
        identity_key="ada subject",
        birth_span=Timespan(date(1924, 10, 30)),
        death_span=Timespan(date(1947, 2, 19), date(1947, 3, 1)),
    )

    assert record.birth_date == "1924-10-30"
    assert record.death_date == "1947-02-19"


_METADATA_LIFESPAN = Timespan(date(1924, 1, 1), date(1924, 12, 31))


@pytest.mark.parametrize(
    ("incoming", "expected"),
    [
        # Starts before the metadata start and ends inside the metadata range.
        (Timespan(date(1923, 6, 1), date(1924, 2, 1)), "1923-06-01"),
        # Starts after the metadata start, so the planned start wins.
        (Timespan(date(1924, 2, 1), date(1924, 3, 1)), "1924-02-01"),
        # Covers the whole metadata range, so the metadata start is kept.
        (Timespan(date(1923, 6, 1), date(1925, 1, 1)), "1924-01-01"),
    ],
)
def test_choose_date_narrows_metadata_start_using_incoming_span(incoming, expected):
    chosen = importer._choose_date(
        "1924-01-01",
        incoming,
        _METADATA_LIFESPAN,
        person_name="Ada Subject",
        kind="birth",
    )

    assert chosen == expected


def test_choose_date_keeps_existing_date_that_is_not_metadata_start():
    chosen = importer._choose_date(
        "1924-06-01",
        Timespan(date(1924, 5, 1), date(1924, 7, 1)),
        _METADATA_LIFESPAN,
        person_name="Ada Subject",
        kind="birth",
    )

    assert chosen == "1924-06-01"


def test_choose_date_rejects_incoming_span_that_misses_existing_date():
    with pytest.raises(biography.PersonBiographyConflictError, match="birth date"):
        importer._choose_date(
            "1924-01-01",
            Timespan(date(1930, 1, 1), date(1930, 12, 31)),
            _METADATA_LIFESPAN,
            person_name="Ada Subject",
            kind="birth",
        )


def test_identity_key_matches_sheet_name_and_person_fields_through_alias():
    """A sheet title and a Person with the reviewed alias share one identity key."""
    aliases = {"johanna stern": "Kaminka, Johanna"}

    sheet_key = biography.identity._identity_from_name("Johanna Stern", aliases)
    person_key = biography.identity._identity_from_person_fields(
        {"given_name": "Johanna", "family_name": "Kaminka"}, aliases
    )
    unrelated_key = biography.identity._identity_from_name("Ada Subject", aliases)

    assert sheet_key == person_key == "kaminka johanna"
    assert unrelated_key == "ada subject"


@pytest.mark.parametrize(
    ("incoming_birth", "expected_birth", "expected_conflicts"),
    [
        (Timespan(date(1924, 10, 30)), Timespan(date(1924, 10, 30)), 0),
        (Timespan(date(1930, 5, 1)), Timespan(date(1924, 1, 1), date(1924, 12, 31)), 1),
    ],
)
def test_merge_biographies_keeps_overlapping_birth_date_and_records_clashes(
    incoming_birth, expected_birth, expected_conflicts
):
    """Two sheets for one person keep the overlapping birth date and log a clash."""
    existing = biography._MutableBiography(
        person_name="Ada Subject",
        identity_key="ada subject",
        birth_span=Timespan(date(1924, 1, 1), date(1924, 12, 31)),
        birth_place="Frankfurt an der Oder",
        source_workbooks={"chronotopi_test.xlsx / Ada Subject"},
    )
    incoming = biography._MutableBiography(
        person_name="Ada Subject",
        identity_key="ada subject",
        birth_span=incoming_birth,
        birth_place="Frankfurt an der Oder (Altstadt 3)",
        source_workbooks={"other_chronotopi.xlsx / Ada Subject"},
    )
    conflicts = []

    biography.merge._merge_biographies(existing, incoming, conflicts)

    assert existing.birth_span == expected_birth
    assert len(conflicts) == expected_conflicts
    assert existing.birth_place == "Frankfurt an der Oder"
    assert existing.source_workbooks == {
        "chronotopi_test.xlsx / Ada Subject",
        "other_chronotopi.xlsx / Ada Subject",
    }


def test_location_name_is_read_once_per_id_and_cleaned(monkeypatch):
    """Read a location name once per ID and return it with whitespace cleaned."""
    endpoints = []

    def fake_api_get(endpoint):
        endpoints.append(endpoint)
        return {"id": 5, "current_name": "  Frankfurt an der Oder  "}

    monkeypatch.setattr(biography.places, "api_get", fake_api_get)
    cache = {}

    assert biography.places._location_name(5, cache) == "Frankfurt an der Oder"
    assert biography.places._location_name("5", cache) == "Frankfurt an der Oder"
    assert endpoints == ["locations/5"]
