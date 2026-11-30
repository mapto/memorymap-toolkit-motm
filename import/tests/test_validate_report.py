"""Tests for the report blocks, the statistics block, and the JSON line locator."""

from validate.report import ERROR, SYNONYMS, VALUES, WARNING, Report
from validate.synonyms import key_lines, key_location


def test_finding_renders_as_a_block_with_every_filled_field():
    report = Report()
    report.add(
        WARNING,
        VALUES,
        "VALUE-NOT-A-LABEL",
        "event_type value is not a taxonomy label",
        value="Gebuurt",
        uses=["a.xlsx [S] row 3, column event_type", "a.xlsx [S] row 9, column event_type"],
        hint="closest label: 'Geburt'",
    )

    text = report.render(None)

    assert "  WARNING VALUE-NOT-A-LABEL" in text
    assert "    value:  Gebuurt" in text
    assert "    uses:   a.xlsx [S] row 3, column event_type" in text
    assert "            a.xlsx [S] row 9, column event_type" in text
    assert "    reason: event_type value is not a taxonomy label" in text
    assert "    hint:   closest label: 'Geburt'" in text
    assert "    where:" not in text


def test_render_ends_with_the_data_block_and_the_summary():
    report = Report()
    report.add(ERROR, VALUES, "X", "bad")
    report.add(WARNING, VALUES, "Y", "odd")
    report.stats.data_rows = 7
    report.stats.dropped_values["event_type"] = 2
    report.stats.dropped_cells["event_type"] = 5

    lines = report.render(None).splitlines()

    assert lines[-1] == "Summary: 1 errors, 1 warnings"
    assert lines.index("== Validated data") < len(lines) - 1
    assert any("a place: 7" in line for line in lines)
    assert any("event_type 2 in 5 cells" in line for line in lines)


def test_limit_caps_findings_but_not_their_uses():
    report = Report()
    for number in range(3):
        report.add(WARNING, VALUES, "W", "odd", value=str(number), uses=["a", "b", "c"])

    text = report.render(1)

    assert text.count("WARNING W") == 1
    assert "WARNING: ... 2 more (use --all)" in text
    assert text.count("            c") == 1


def test_key_location_names_the_line_of_an_entry(tmp_path):
    path = tmp_path / "synonyms.json"
    path.write_text(
        '{\n  "aliases": {\n    "Genua": "Genova"\n  },\n'
        '  "canonical_parents": {\n    "Genua": "Italien"\n  }\n}\n',
        encoding="utf-8",
    )

    assert key_location(path, "aliases", "Genua") == "synonyms.json line 3, aliases['Genua']"
    assert key_location(path, "canonical_parents", "Genua").startswith(
        "synonyms.json line 6"
    )
    assert key_lines(path, "Genua") == [3, 6]
    assert key_location(path, "aliases", "Missing") == "synonyms.json, aliases['Missing']"


def test_unknown_synonym_section_is_a_finding_with_its_line(tmp_path, monkeypatch):
    from validate import synonym_readers

    path = tmp_path / "location_taxonomy_synonyms.json"
    path.write_text('{\n  "aliases": {},\n  "surprise": {}\n}\n', encoding="utf-8")
    monkeypatch.setattr(synonym_readers, "LOCATION_TAXONOMY_SYNONYMS_PATH", path)
    report = Report()

    synonym_readers.read_location_synonyms(report)

    finding = next(f for f in report.findings if f.code == "SYN-UNKNOWN-SECTION")
    assert finding.section == SYNONYMS
    assert finding.value == "surprise"
    assert finding.where.endswith("line 3")
