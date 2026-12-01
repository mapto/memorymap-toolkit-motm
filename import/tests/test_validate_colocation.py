"""Tests for the place classifier and the place check, using a small GO taxonomy."""

from taxonomy import ROOT_KEY, Hierarchy, Taxonomy
from taxonomy_import import import_taxonomy
from validate import places
from validate.colocation import (
    OUTCOME_DIRECT,
    OUTCOME_FAILED,
    OUTCOME_SUPPLEMENTAL,
    OUTCOME_UNMAPPED,
    classify_locations,
    collect_events,
    event_locations,
)
from validate.places import check_places
from validate.report import ERROR, Report

CELL = "chronotopoi_test.xlsx [Test] row"


def _importer():
    taxonomy = Taxonomy(
        hierarchy=Hierarchy(
            {
                ROOT_KEY: ["GO – geographischer Ort"],
                "GO – geographischer Ort": ["Deutschland", "Italien"],
                "Deutschland": ["Gießen"],
                "Gießen": [],
                "Italien": [],
            }
        )
    )
    next_id = iter(range(1, 50))
    return import_taxonomy(taxonomy, lambda label, **kwargs: next(next_id))


def _row(excel_row, event_label, place_name, place_detail="", start_location=""):
    return {
        "source_workbook": "chronotopoi_test.xlsx",
        "name": "Test",
        "excel_row": str(excel_row),
        "event_label": event_label,
        "place_name": place_name,
        "place_detail": place_detail,
        "start_location": start_location,
    }


def _outcome(name):
    return classify_locations(_importer(), [name])[name]


def test_existing_go_label_is_placed_directly():
    assert _outcome("Gießen").outcome == OUTCOME_DIRECT


def test_unknown_place_with_parent_hint_becomes_supplemental():
    assert _outcome("Genua").outcome == OUTCOME_SUPPLEMENTAL


def test_reviewed_exclusion_is_unmapped_not_failed():
    assert _outcome("Koblenz").outcome == OUTCOME_UNMAPPED


def test_place_without_parent_hint_fails_with_a_reason():
    placement = _outcome("Unknown Canonical Place")

    assert placement.outcome == OUTCOME_FAILED
    assert placement.detail


def test_outcome_does_not_depend_on_the_order_of_names():
    """Creating a child's parent hint must not turn the parent into a direct name.

    ``Lydda Airport`` has the parent hint ``Tel Aviv``. Placing the airport first
    creates ``Tel Aviv`` as a supplemental node. A later exact lookup would find
    that node, so ``Tel Aviv`` must be classified before any node is created.
    """
    names = ["Lydda Airport", "Tel Aviv"]

    forward = classify_locations(_importer(), names)
    backward = classify_locations(_importer(), reversed(names))

    assert forward == backward
    assert forward["Tel Aviv"].outcome == OUTCOME_SUPPLEMENTAL
    assert forward["Lydda Airport"].outcome == OUTCOME_SUPPLEMENTAL


def test_event_locations_use_place_detail_and_skip_blank_and_equal_starts():
    rows = [
        _row(5, "Umzug", "Gießen", "Marktplatz 11", start_location="Genua"),
        _row(6, "Zug", "Gießen", start_location="Gießen"),
        _row(7, "", "Koblenz", start_location="nan"),
        _row(8, "Brief", "Koblenz", start_location="nan"),
    ]

    usage = event_locations(rows)

    assert set(usage) == {"Gießen (Marktplatz 11)", "Genua", "Gießen", "Koblenz"}
    assert usage["Gießen (Marktplatz 11)"] == [f"{CELL} 5, column place_name"]
    assert usage["Genua"] == [f"{CELL} 5, start location (previous place)"]
    assert usage["Gießen"] == [f"{CELL} 6, column place_name"]
    assert usage["Koblenz"] == [f"{CELL} 8, column place_name"]


def test_events_are_counted_as_prepared_or_skipped():
    rows = [_row(5, "Umzug", "Gießen"), _row(6, "", "Koblenz"), _row(7, "Zug", "")]

    events = collect_events(rows)

    assert (events.prepared, events.skipped) == (1, 2)


def test_trailing_question_mark_does_not_split_a_location():
    rows = [
        _row(5, "Umzug", "Genua?", start_location="Genua"),
        _row(6, "Zug", "Gießen", start_location="Genua?"),
        _row(7, "Brief", "?", start_location="Gießen?"),
    ]

    usage = event_locations(rows)

    assert set(usage) == {"Genua", "Gießen", "?"}
    assert usage["Genua"] == [
        f"{CELL} 5, column place_name",
        f"{CELL} 6, start location (previous place)",
    ]
    assert usage["Gießen"] == [
        f"{CELL} 6, column place_name",
        f"{CELL} 7, start location (previous place)",
    ]


def test_place_check_combines_event_and_rebuild_names(monkeypatch):
    """Only failed names are findings; the others are counted in the statistics."""
    rebuild = {
        "Gießen": ["location rebuild: chronotopi workbooks under data/"],
        "Koblenz": ["locations.xlsx, location column"],
        "Another Unknown": ["location rebuild: metadati workbooks under data/"],
    }
    monkeypatch.setattr(places, "_rebuild_names", lambda: rebuild)
    rows = [
        _row(5, "Umzug", "Gießen", start_location="Genua"),
        _row(6, "Brief", "Unknown Canonical Place"),
    ]
    report = Report()

    check_places(report, _importer(), None, rows)

    errors = {finding.value: finding for finding in report.findings}
    assert set(errors) == {"Unknown Canonical Place", "Another Unknown"}
    assert report.count(ERROR) == 2
    assert errors["Unknown Canonical Place"].uses == (f"{CELL} 6, column place_name",)
    assert errors["Another Unknown"].uses == (
        "location rebuild: metadati workbooks under data/",
    )
    assert errors["Another Unknown"].code == "PLACE-UNRESOLVED"
    stats = report.stats
    assert stats.locations[OUTCOME_DIRECT] == 1
    assert stats.locations[OUTCOME_SUPPLEMENTAL] == 1
    assert stats.locations[OUTCOME_UNMAPPED] == 1
    assert stats.locations[OUTCOME_FAILED] == 2
    assert (stats.events_prepared, stats.events_skipped) == (2, 0)


def test_missing_importer_is_an_error_so_a_skipped_check_is_not_clean():
    report = Report()

    check_places(report, None, None, [])

    assert report.count(ERROR) == 1
    assert report.findings[0].code == "PLACE-SKIPPED"
