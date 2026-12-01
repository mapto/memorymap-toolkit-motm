"""Tests for the dry-run value checks and the metadati pairing of the validation."""

from taxonomy import ROOT_KEY, Hierarchy, Taxonomy
from taxonomy_import import import_taxonomy
from validate import paths
from validate.persons import check_person_associations
from validate.report import ERROR, WARNING, Report
from validate.values import check_values


def _importer():
    taxonomy = Taxonomy(
        hierarchy=Hierarchy(
            {
                ROOT_KEY: ["Zeitangaben"],
                "Zeitangaben": ["1. Weltkrieg"],
                "1. Weltkrieg": [],
            }
        )
    )
    ids = iter(range(1, 50))
    return import_taxonomy(taxonomy, lambda label, **kwargs: next(ids))


def test_unknown_date_label_is_not_reported_as_dropped():
    """The import creates a concept for an unknown label, so nothing is reported."""
    report = Report()
    where = {"source_workbook": "chronotopoi_a.xlsx", "name": "A"}
    rows = [
        {**where, "excel_row": "2", "date_label": "1. Weltkrieg"},
        {**where, "excel_row": "3", "date_label": "Oktober 1938"},
    ]

    check_values(report, rows, ["date_label"], _importer(), {})

    assert report.findings == []
    assert not report.stats.dropped_values


def _source_dir(tmp_path, monkeypatch, *names):
    """Create a metadata source folder with the given files and point the validator at it."""
    source = tmp_path / "source"
    source.mkdir()
    for name in names:
        (source / name).write_bytes(b"")
    monkeypatch.setattr(paths, "SOURCE_DIR", source)
    return source


def test_paired_workbooks_have_no_association_findings(tmp_path, monkeypatch):
    """A chronotopoi workbook with its metadati workbook produces no findings."""
    _source_dir(tmp_path, monkeypatch, "metadati_stern.xlsx")
    report = Report()

    check_person_associations(report, [tmp_path / "chronotopoi_stern.xlsx"])

    assert report.findings == []


def test_missing_metadati_workbook_is_an_error(tmp_path, monkeypatch):
    """A chronotopoi workbook without its metadati workbook stops augmentation."""
    _source_dir(tmp_path, monkeypatch)
    report = Report()

    check_person_associations(report, [tmp_path / "chronotopoi_stern.xlsx"])

    assert report.count(ERROR) == 1
    assert "metadati_stern.xlsx is missing" in report.findings[0].reason
    assert report.findings[0].value == "chronotopoi_stern.xlsx"


def test_chronotopi_prefix_is_rejected(tmp_path, monkeypatch):
    """Only the chronotopoi prefix pairs, so chronotopi_<name>.xlsx is an error."""
    _source_dir(tmp_path, monkeypatch, "metadati_stern.xlsx")
    report = Report()

    check_person_associations(report, [tmp_path / "chronotopi_stern.xlsx"])

    assert report.count(ERROR) == 1
    assert "does not follow chronotopoi_<name>.xlsx" in report.findings[0].reason
    # The metadati file is now unpaired, so it is also reported as a warning.
    assert report.count(WARNING) == 1


def test_chronotopoi_without_name_is_rejected(tmp_path, monkeypatch):
    """A chronotopoi file with an empty name does not pair with anything."""
    _source_dir(tmp_path, monkeypatch)
    report = Report()

    check_person_associations(report, [tmp_path / "chronotopoi_"])

    assert report.count(ERROR) == 1
    assert "does not follow chronotopoi_<name>.xlsx" in report.findings[0].reason


def test_pairing_is_case_sensitive(tmp_path, monkeypatch):
    """chronotopoi_GILEAD.xlsx needs metadati_GILEAD.xlsx, not a lowercase variant."""
    _source_dir(tmp_path, monkeypatch, "metadati_gilead.xlsx")
    report = Report()

    check_person_associations(report, [tmp_path / "chronotopoi_GILEAD.xlsx"])

    assert report.count(ERROR) == 1
    assert "metadati_GILEAD.xlsx is missing" in report.findings[0].reason
    assert report.count(WARNING) == 1


def test_unpaired_metadati_workbook_is_a_warning(tmp_path, monkeypatch):
    """A metadati workbook with no chronotopoi workbook is reported as a warning."""
    _source_dir(tmp_path, monkeypatch, "metadati_bea_green.xlsx")
    report = Report()

    check_person_associations(report, [])

    assert report.count(ERROR) == 0
    assert report.count(WARNING) == 1
    assert report.findings[0].value == "metadati_bea_green.xlsx"
    assert report.findings[0].code == "PERSON-METADATA-UNPAIRED"
