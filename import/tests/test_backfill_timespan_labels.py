"""Unit tests for backfill_timespan_labels.plan_label_updates (no server needed)."""

import backfill_timespan_labels as backfill
from backfill_timespan_labels import LabelRow, LabelUpdate


def span(span_id, start="1933-01-01", end=None, certainty=None, label=""):
    return {
        "id": span_id,
        "start": start,
        "end": end,
        "certainty": certainty,
        "label": label,
    }


def event(event_id, description, timespan, persons):
    return {
        "id": event_id,
        "description": description,
        "timespan": timespan,
        "persons": persons,
    }


PERSONS = [
    {"id": 1, "given_name": "Ada", "family_name": "Brodsky"},
    {"id": 2, "given_name": "Max", "family_name": "Bernhard"},
]


def row(sheet, label, event_label="Deportation"):
    return LabelRow(sheet, event_label, "1933-01-01", None, None, label)


def test_single_label_updates_all_events_sharing_the_timespan():
    updates, stats = backfill.plan_label_updates(
        [row("Ada Brodsky", "1933")],
        [event(10, "Deportation", 1, [1]), event(11, "Deportation", 1, [2])],
        [span(1)],
        PERSONS,
    )

    assert updates == [
        LabelUpdate(10, "1933-01-01", None, None, "1933"),
        LabelUpdate(11, "1933-01-01", None, None, "1933"),
    ]
    assert stats["update"] == 2


def test_conflicting_labels_are_resolved_by_person():
    updates, stats = backfill.plan_label_updates(
        [row("Ada Brodsky", "1933"), row("Max Bernhard", "Anfang 1933")],
        [event(10, "Deportation", 1, [1]), event(11, "Deportation", 1, [2])],
        [span(1)],
        PERSONS,
    )

    assert {(u.event_id, u.label) for u in updates} == {
        (10, "1933"),
        (11, "Anfang 1933"),
    }
    assert stats["ambiguous"] == 0


def test_married_name_sheet_matches_by_first_name():
    persons = [{"id": 3, "given_name": "Claire", "family_name": "Thalheimer"}]

    updates, stats = backfill.plan_label_updates(
        [row("Claire Stern", "1933"), row("Julius Stern", "bis 1933")],
        [event(10, "Deportation", 1, [3])],
        [span(1)],
        persons,
    )

    assert updates == [LabelUpdate(10, "1933-01-01", None, None, "1933")]
    assert stats["ambiguous"] == 0


def test_unresolvable_conflict_is_left_alone_and_counted():
    updates, stats = backfill.plan_label_updates(
        [row("Tante 1", "1933"), row("Brother", "Anfang 1933")],
        [event(10, "Deportation", 1, [1])],
        [span(1)],
        PERSONS,
    )

    assert updates == []
    assert stats["ambiguous"] == 1


def test_blank_label_and_existing_label_are_skipped():
    updates, stats = backfill.plan_label_updates(
        [row("Ada Brodsky", ""), row("Ada Brodsky", "1933", "Birth")],
        [event(10, "Deportation", 1, [1]), event(11, "Birth", 2, [1])],
        [span(1), span(2, label="1933")],
        PERSONS,
    )

    assert updates == []
    assert stats["no_label"] == 1
    assert stats["already_labelled"] == 1


def test_named_period_label_is_applied_to_the_event_with_the_row_dates():
    period_row = LabelRow(
        "David Kaminka",
        "Soldat",
        "1914-07-28",
        "1918-11-11",
        "probable",
        "1. Weltkrieg",
    )

    updates, stats = backfill.plan_label_updates(
        [period_row],
        [event(10, "Soldat", 1, [1])],
        [span(1, "1914-07-28", "1918-11-11", "probable")],
        PERSONS,
    )

    assert updates == [
        LabelUpdate(10, "1914-07-28", "1918-11-11", "probable", "1. Weltkrieg")
    ]
    assert stats["update"] == 1


def test_undated_event_is_not_labelled_by_a_dated_row():
    updates, stats = backfill.plan_label_updates(
        [row("Ada Brodsky", "1933")], [event(10, "Deportation", None, [1])], [], PERSONS
    )

    assert updates == []
    assert stats["unmatched_rows"] == 1


def test_load_label_rows_takes_dates_from_the_date_columns_only(tmp_path):
    import pandas as pd

    columns = ["event_label", "date_start", "date_end", "date_certainty", "date_label"]
    sheet = pd.DataFrame(
        [
            ["Soldat", "1914-07-28", "1918-11-11", "probable", "1. Weltkrieg"],
            ["Flight", "", "", "", "1. Weltkrieg"],
            ["Birth", "1933", "", "certain", "1933"],
        ],
        columns=columns,
    )
    with pd.ExcelWriter(tmp_path / "chronotopi.xlsx") as writer:
        sheet.to_excel(writer, sheet_name="David Kaminka", index=False)

    rows = backfill.load_label_rows(tmp_path)

    assert rows == [
        LabelRow(
            "David Kaminka",
            "Soldat",
            "1914-07-28",
            "1918-11-11",
            "probable",
            "1. Weltkrieg",
        ),
        LabelRow("David Kaminka", "Birth", "1933-01-01", None, "certain", "1933"),
    ]


def test_rows_without_a_matching_event_are_counted():
    updates, stats = backfill.plan_label_updates(
        [row("Ada Brodsky", "1933")], [], [], PERSONS
    )

    assert updates == []
    assert stats["unmatched_rows"] == 1


def test_apply_updates_patches_event_with_labelled_timespan(monkeypatch):
    patched = []
    monkeypatch.setattr(
        backfill,
        "get_or_create_timespan",
        lambda start, end, certainty, label=None: f"{start}|{label}",
    )
    monkeypatch.setattr(
        backfill,
        "api_patch",
        lambda endpoint, obj_id, payload: patched.append((endpoint, obj_id, payload)),
    )

    backfill.apply_updates([LabelUpdate(10, "1933-01-01", None, None, "1933")])

    assert patched == [("events", 10, {"timespan": "1933-01-01|1933"})]
