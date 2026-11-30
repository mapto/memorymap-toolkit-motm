"""Backfill ``Timespan.label`` on events that were imported before labels existed.

``events.create_event_timespan`` now sends the chronotopoi ``date_label`` with
each timespan. Events imported earlier point at timespans without a label, and
those timespans are shared between events that have the same dates. This module
re-reads the chronotopoi workbooks and attaches a labelled timespan to each
matching event, so a full reimport (``import.sh``, which flushes the database) is
not needed.

An event matches a workbook row when its description equals the row's
``event_label`` and its timespan has the dates and certainty that the importer
derives from ``date_start``, ``date_end``, and ``date_certainty``. When rows with
the same key disagree on the label, the row whose sheet name matches one of the
event's persons decides, first by full name and then by first name alone. Events that stay ambiguous or unmatched keep their
dates as the displayed text and are counted in the summary.

Run it against a running server (dry run by default)::

    python backfill_timespan_labels.py          # report only
    python backfill_timespan_labels.py --apply  # patch events
"""

import argparse
from collections import Counter, defaultdict
from glob import glob
from pathlib import Path
from typing import NamedTuple

import pandas as pd

from api_client import api_get, api_patch, get_or_create_timespan, login
from timespan import parse_date
from utils import clean_str

DATA_ROOT = Path(__file__).resolve().parents[1] / "data" / "nuove schede"


class LabelRow(NamedTuple):
    """The workbook fields that identify an event's timespan and its label."""

    sheet: str
    event_label: str
    start: str | None
    end: str | None
    certainty: str | None
    label: str


class LabelUpdate(NamedTuple):
    """One event that must point at the timespan with ``label``."""

    event_id: int
    start: str | None
    end: str | None
    certainty: str | None
    label: str


def normalize_label(value) -> str:
    """Collapse whitespace the way ``events.create_event_timespan`` does."""
    return " ".join(clean_str(value).split())


def read_sheet(path, sheet) -> pd.DataFrame:
    """Read one person sheet, locating the header row like ``chronotopi.ipynb``."""
    preview = pd.read_excel(path, sheet_name=sheet, header=None, nrows=10)
    header_row = next(
        (
            int(index)
            for index, values in preview.iterrows()
            if "event_label" in {str(v).strip() for v in values if pd.notna(v)}
        ),
        None,
    )
    if header_row is None:
        return pd.DataFrame()
    df = pd.read_excel(path, sheet_name=sheet, header=header_row)
    return df.astype(str).fillna("")


def load_label_rows(root=DATA_ROOT) -> list[LabelRow]:
    """Return one ``LabelRow`` per workbook row that the importer turns into an event."""
    rows = []
    for path in sorted(glob(f"{root}/*chronotop*")):
        if path.endswith(":Zone.Identifier"):
            continue
        for sheet in pd.ExcelFile(path).sheet_names:
            if sheet.startswith("_"):
                continue
            for _, row in read_sheet(path, sheet).iterrows():
                if not clean_str(row.get("event_label", "")):
                    continue
                start = parse_date(clean_str(row.get("date_start", "")))
                end = parse_date(clean_str(row.get("date_end", "")))
                if not (start or end):
                    continue
                rows.append(
                    LabelRow(
                        sheet=sheet,
                        event_label=clean_str(row["event_label"]),
                        start=start,
                        end=end,
                        certainty=clean_str(row.get("date_certainty", "")) or None,
                        label=normalize_label(row.get("date_label", "")),
                    )
                )
    return rows


def name_tokens(value) -> frozenset[str]:
    return frozenset(clean_str(value).casefold().replace(",", " ").split())


def sheet_matches_person(sheet, person, strict=True) -> bool:
    """Return True when the sheet name identifies the person.

    Strict matching needs every word of the sheet name in the person's name or
    previous name. The lenient form only compares first names, for people whose
    sheet carries a married name that the Person record does not, such as sheet
    ``Claire Stern`` for the person ``Claire Thalheimer``.
    """
    wanted = name_tokens(sheet)
    if not wanted:
        return False
    if not strict:
        given = name_tokens(person.get("given_name", ""))
        first = clean_str(sheet).casefold().split()[0]
        return first in given
    names = [
        f"{person.get('given_name', '')} {person.get('family_name', '')}",
        f"{person.get('previous_given_name', '')} "
        f"{person.get('previous_family_name', '')}",
    ]
    return any(wanted <= name_tokens(name) for name in names)


def _labels_for_event(event, key_rows, persons_by_id) -> set[str]:
    """Return the labels that apply to one event sharing a key with the rows.

    A single label across all rows applies directly. Otherwise the rows whose
    sheet names a person of the event decide, first with strict and then with
    lenient matching. An empty set means the rows cannot pick one label.
    """
    all_labels = {row.label for row in key_rows}
    if len(all_labels) == 1:
        return all_labels
    event_persons = [persons_by_id.get(pid) for pid in event["persons"]]
    for strict in (True, False):
        labels = {
            row.label
            for row in key_rows
            if any(
                p and sheet_matches_person(row.sheet, p, strict) for p in event_persons
            )
        }
        if labels:
            return labels
    return set()


def plan_label_updates(rows, events, timespans, persons):
    """Decide which events need which label.

    Args:
        rows: ``LabelRow`` items from ``load_label_rows``.
        events: Event dicts from the API (``id``, ``description``, ``timespan``,
            ``persons``).
        timespans: Timespan dicts from the API (``id``, ``start``, ``end``,
            ``certainty``, ``label``).
        persons: Person dicts from the API.

    Returns:
        ``(updates, stats)``: a list of ``LabelUpdate`` and a ``Counter`` with the
        keys ``update``, ``already_labelled``, ``no_label``, ``ambiguous``, and
        ``unmatched_rows``.
    """
    timespans_by_id = {t["id"]: t for t in timespans}
    persons_by_id = {p["id"]: p for p in persons}

    events_by_key = defaultdict(list)
    for event in events:
        span = timespans_by_id.get(event.get("timespan"))
        if span:
            key = (
                event.get("description") or "",
                span["start"],
                span["end"],
                span["certainty"] or None,
            )
            events_by_key[key].append(event)

    rows_by_key = defaultdict(list)
    for row in rows:
        rows_by_key[(row.event_label, row.start, row.end, row.certainty)].append(row)

    updates = []
    stats = Counter()
    for key, key_rows in rows_by_key.items():
        key_events = events_by_key.get(key, [])
        if not key_events:
            stats["unmatched_rows"] += len(key_rows)
            continue
        for event in key_events:
            labels = _labels_for_event(event, key_rows, persons_by_id)
            if len(labels) != 1:
                stats["ambiguous"] += 1
                continue
            label = next(iter(labels))
            if not label:
                stats["no_label"] += 1
            elif timespans_by_id[event["timespan"]].get("label") == label:
                stats["already_labelled"] += 1
            else:
                stats["update"] += 1
                updates.append(LabelUpdate(event["id"], key[1], key[2], key[3], label))
    return updates, stats


def apply_updates(updates) -> None:
    """Point each event at its labelled timespan, creating timespans as needed."""
    for update in updates:
        timespan_id = get_or_create_timespan(
            update.start, update.end, update.certainty, label=update.label
        )
        api_patch("events", update.event_id, {"timespan": timespan_id})


def main(apply=False) -> Counter:
    login()
    rows = load_label_rows()
    updates, stats = plan_label_updates(
        rows, api_get("events"), api_get("timespans"), api_get("persons")
    )
    if apply:
        apply_updates(updates)
    print(f"{len(rows)} workbook rows with dates")
    for name, count in sorted(stats.items()):
        print(f"  {name}: {count}")
    print("Applied." if apply else "Dry run. Use --apply to patch events.")
    return stats


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--apply", action="store_true", help="patch the events")
    main(parser.parse_args().apply)
