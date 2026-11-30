"""Tests for the location colocation check, using a small GO taxonomy in memory."""

from taxonomy import ROOT_KEY, Taxonomy
from taxonomy_import import import_taxonomy
from validate.colocation import (
    OUTCOME_DIRECT,
    OUTCOME_FAILED,
    OUTCOME_SUPPLEMENTAL,
    OUTCOME_UNMAPPED,
    check_colocation,
    check_locations,
    describe_uses,
    event_locations,
    place_location,
)
from validate.report import ERROR, INFO, Report


def _importer():
    taxonomy = Taxonomy(
        hierarchy={
            ROOT_KEY: ["GO – geographischer Ort"],
            "GO – geographischer Ort": ["Deutschland", "Italien"],
            "Deutschland": ["Gießen"],
            "Gießen": [],
            "Italien": [],
        }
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


def test_existing_go_label_is_placed_directly():
    assert place_location(_importer(), "Gießen").outcome == OUTCOME_DIRECT


def test_unknown_place_with_parent_hint_becomes_supplemental():
    assert place_location(_importer(), "Genua").outcome == OUTCOME_SUPPLEMENTAL


def test_reviewed_exclusion_is_unmapped_not_failed():
    assert place_location(_importer(), "Koblenz").outcome == OUTCOME_UNMAPPED


def test_place_without_parent_hint_fails_with_a_reason():
    placement = place_location(_importer(), "Unknown Canonical Place")

    assert placement.outcome == OUTCOME_FAILED
    assert placement.detail


def test_event_locations_use_place_detail_and_skip_blank_and_equal_starts():
    rows = [
        _row(5, "Umzug", "Gießen", "Marktplatz 11", start_location="Genua"),
        _row(6, "Zug", "Gießen", start_location="Gießen"),
        _row(7, "", "Koblenz", start_location="nan"),
        _row(8, "Brief", "Koblenz", start_location="nan"),
    ]

    usage = event_locations(rows)

    assert set(usage) == {"Gießen (Marktplatz 11)", "Genua", "Gießen", "Koblenz"}
    assert usage["Gießen (Marktplatz 11)"] == ["chronotopoi_test.xlsx [Test] row 5"]
    assert usage["Genua"] == ["chronotopoi_test.xlsx [Test] row 5"]
    assert usage["Gießen"] == ["chronotopoi_test.xlsx [Test] row 6"]
    assert usage["Koblenz"] == ["chronotopoi_test.xlsx [Test] row 8"]


def test_trailing_question_mark_does_not_split_a_location():
    rows = [
        _row(5, "Umzug", "Genua?", start_location="Genua"),
        _row(6, "Zug", "Gießen", start_location="Genua?"),
        _row(7, "Brief", "?", start_location="Gießen?"),
    ]

    usage = event_locations(rows)

    assert set(usage) == {"Genua", "Gießen", "?"}
    assert usage["Genua"] == [
        "chronotopoi_test.xlsx [Test] row 5",
        "chronotopoi_test.xlsx [Test] row 6",
    ]
    assert usage["Gießen"] == [
        "chronotopoi_test.xlsx [Test] row 6",
        "chronotopoi_test.xlsx [Test] row 7",
    ]


def test_only_unplaceable_names_are_errors():
    report = Report()
    usage = {
        "Gießen": ["row 1"],
        "Genua": ["row 2"],
        "Koblenz": ["row 3"],
        "Unknown Canonical Place": ["row 4"],
    }

    check_locations(report, _importer(), usage)

    assert report.count(ERROR) == 1
    assert "Unknown Canonical Place" in report.findings[0].message
    assert report.count(INFO) == 1
    assert "Gießen" not in report.findings[0].message
    assert "Genua" not in report.findings[0].message
    assert "Koblenz" not in report.findings[0].message


def test_missing_importer_is_an_error_so_a_skipped_check_is_not_clean():
    report = Report()

    check_colocation(report, None, [])

    assert report.count(ERROR) == 1
    assert "skipped" in report.findings[0].message


def test_describe_uses_names_the_first_uses_and_counts_the_rest():
    assert describe_uses(["a", "b"]) == "a; b"
    assert describe_uses(["a", "b", "c", "d"]) == "a; b and 2 more"
