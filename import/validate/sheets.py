"""Reading the chronotopi sheets, and checks of the sheets and their rows."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping, Sequence

import openpyxl
import pandas as pd

from taxonomy import TaxonomyError
from taxonomy_import import TaxonomyImport
from validate.report import ERROR, SHEETS, WARNING, Report
from validate.rows import TIME_COLUMN, cell, location_of, use_of


@dataclass(frozen=True)
class LoadedSheet:
    """One chronotopi sheet, identified by its workbook file name.

    ``load_chronotopi`` adds one entry for each sheet it reads, skipping sheets
    whose names start with an underscore. ``check_sheets`` resolves the sheet
    name to a person, and ``label`` is the text used in findings.
    """

    workbook: str
    sheet: str

    @property
    def label(self) -> str:
        return f"{self.workbook} [{self.sheet}]"


@dataclass
class ChronotopiData:
    """Chronotopi tables built the way cells 5 (overview) and 9 (frame) build them.

    ``overview`` maps each opened workbook path to all of its sheet names,
    including the underscore sheets that are skipped. ``frame`` has one row per
    data row, with ``name``, ``source_workbook``, and ``excel_row`` added, and
    every cell is text. A blank cell reads as ``nan``. ``loaded`` lists the sheets
    that were read. Unreadable workbooks and legacy sheets are left out, so the
    tables can differ from the notebook's. The sheet and biography checks read
    ``overview``; the row and value checks read ``frame``.
    """

    overview: dict[str, list[str]]
    frame: pd.DataFrame
    loaded: list[LoadedSheet]


def read_sheet(report: Report, path: Path, sheet: str) -> pd.DataFrame | None:
    """Load one sheet as cell 9 does, locating the header by its event_label cell.

    The header is searched for in the first ten rows. If none has ``event_label``,
    an ERROR is reported and row 1 is used, as the notebook does. A legacy sheet
    with unnamed columns is skipped with a WARNING, where the notebook renames the
    columns. The frame gets ``name``, ``source_workbook``, and ``excel_row``
    columns, where ``excel_row`` is the spreadsheet row of each data row. Repeated
    headers are renamed by pandas (for example ``place_name.1``) before the
    duplicate check runs, so that WARNING is not reached in practice.
    """
    where = f"{path.name} [{sheet}]"
    preview = pd.read_excel(path, sheet_name=sheet, header=None, nrows=10)
    preview_rows = preview.itertuples(index=False, name=None)
    header_row = next(
        (
            position
            for position, values in enumerate(preview_rows)
            if "event_label"
            in {str(value).strip() for value in values if pd.notna(value)}
        ),
        None,
    )
    if header_row is None:
        report.add(
            ERROR,
            SHEETS,
            "SHEET-NO-HEADER",
            "no 'event_label' header in the first 10 rows; the notebook reads row 1 as the header",
            value="event_label",
            where=where,
        )
        header_row = 0
    frame = pd.read_excel(path, sheet_name=sheet, header=header_row)
    if "Unnamed:" in str(frame.columns[0]):
        report.add(
            WARNING,
            SHEETS,
            "SHEET-LEGACY-LAYOUT",
            "legacy layout without named columns; the notebook renames them and this check skips the sheet",
            where=where,
        )
        return None
    duplicated = [str(column) for column in frame.columns[frame.columns.duplicated()]]
    if duplicated:
        report.add(
            WARNING,
            SHEETS,
            "SHEET-DUPLICATE-COLUMN",
            "duplicate column headers; only the first column of each name is read",
            value=", ".join(duplicated),
            where=f"{where} row {header_row + 1}",
        )
    frame = frame.astype(str)
    frame["name"] = sheet
    frame["source_workbook"] = path.name
    frame["excel_row"] = [header_row + index + 2 for index in range(len(frame))]
    return frame


def load_chronotopi(report: Report, workbooks: Sequence[Path]) -> ChronotopiData:
    """Read every chronotopi sheet into one table, as cells 5 and 9 do.

    A workbook that openpyxl cannot open is left out here, because ``check_files``
    already reports it. Sheets whose names start with an underscore are listed in
    ``overview`` but not read. When no sheet is read, the frame is empty but keeps
    the four key columns that the later checks use.
    """
    overview: dict[str, list[str]] = {}
    loaded: list[LoadedSheet] = []
    frames: list[pd.DataFrame] = []
    for path in workbooks:
        try:
            workbook = openpyxl.load_workbook(path, read_only=True)
        except Exception:
            continue  # already reported under Files
        sheet_names = list(workbook.sheetnames)
        workbook.close()
        overview[str(path)] = sheet_names
        for sheet in sheet_names:
            if sheet.startswith("_"):
                continue
            frame = read_sheet(report, path, sheet)
            if frame is not None:
                frames.append(frame)
                loaded.append(LoadedSheet(path.name, sheet))
    if frames:
        combined = pd.concat(frames, ignore_index=True).astype(str)
        add_locations(combined)
    else:
        combined = pd.DataFrame(
            columns=["name", "source_workbook", "excel_row", "place_name"]
        )
    return ChronotopiData(overview, combined, loaded)


def add_locations(frame: pd.DataFrame) -> None:
    """Mirror the end of cell 9: start_location is the previous place of the same sheet.

    The rows must already be in sheet order. ``end_location`` is ``place_name``.
    A blank place reads as the text ``nan`` (see ``read_sheet``). This function
    treats that text as a place, as the notebook does, so the start location of the
    row after a blank place can be ``nan``.
    """
    if "place_name" not in frame.columns:
        frame["place_name"] = ""
    previous: dict[str, str] = {}
    starts: list[str] = []
    for name, place in zip(frame["name"], frame["place_name"]):
        end = str(place).strip()
        starts.append(previous.get(str(name), end))
        if end:
            previous[str(name)] = end
    frame["start_location"] = starts
    frame["end_location"] = frame["place_name"]


def check_sheets(
    report: Report,
    chrono: ChronotopiData,
    importer: TaxonomyImport | None,
) -> None:
    """Check the loaded sheets: stray spaces, duplicates, and people.

    The counts of loaded sheets and of underscore sheets that are skipped go to
    the statistics. A sheet name with stray spaces is a WARNING. A sheet name found
    in more than one workbook is a WARNING, because events from both are attached
    to one person. With a dry-run importer, each sheet name is resolved to a
    Personae concept: an ambiguous name is an ERROR, and a name that resolves to
    nothing is a WARNING, since its events get no person. Without an importer, the
    person checks are skipped with one WARNING.
    """
    report.stats.sheets_loaded = len(chrono.loaded)
    report.stats.sheets_skipped = sum(
        sheet.startswith("_") for sheets in chrono.overview.values() for sheet in sheets
    )
    _check_sheet_names(report, chrono.loaded)
    if importer is None:
        report.add(
            WARNING,
            SHEETS,
            "SHEET-PERSON-CHECK-SKIPPED",
            "person checks skipped: the dry-run taxonomy import did not complete",
        )
        return
    _check_sheet_persons(report, chrono.loaded, importer)


def _check_sheet_names(report: Report, loaded: Sequence[LoadedSheet]) -> None:
    """Warn about sheet names with stray spaces and names used in several workbooks."""
    workbooks_by_sheet: defaultdict[str, set[str]] = defaultdict(set)
    for item in loaded:
        workbooks_by_sheet[item.sheet].add(item.workbook)
        if item.sheet != item.sheet.strip() or "  " in item.sheet:
            report.add(
                WARNING,
                SHEETS,
                "SHEET-STRAY-SPACES",
                "sheet name has stray spaces",
                value=repr(item.sheet),
                where=item.label,
            )
    for sheet, workbooks in sorted(workbooks_by_sheet.items()):
        if len(workbooks) > 1:
            report.add(
                WARNING,
                SHEETS,
                "SHEET-DUPLICATE-NAME",
                "the sheet name is used in several workbooks; events from both are attached to one person",
                value=sheet,
                uses=[f"{workbook} [{sheet}]" for workbook in sorted(workbooks)],
            )


def _check_sheet_persons(
    report: Report, loaded: Sequence[LoadedSheet], importer: TaxonomyImport
) -> None:
    """Resolve each sheet name to a Personae concept and report the failures."""
    for item in loaded:
        report.stats.persons_checked += 1
        try:
            person = importer.resolve_person(item.sheet)
        except TaxonomyError as exc:
            report.add(
                ERROR,
                SHEETS,
                "SHEET-PERSON-AMBIGUOUS",
                f"person name is ambiguous ({exc})",
                value=item.sheet,
                where=item.label,
            )
            continue
        if person is None:
            report.add(
                WARNING,
                SHEETS,
                "SHEET-PERSON-UNRESOLVED",
                "the sheet name does not resolve to a Personae concept; its events get no person",
                value=item.sheet,
                where=item.label,
            )
        else:
            report.stats.persons_resolved += 1


def check_rows(report: Report, rows: Sequence[Mapping[Any, Any]]) -> None:
    """Find rows the import skips and events that repeat an earlier row.

    ``prepare_event_data`` in ``events`` returns nothing for a row without an event
    label or without a place, so the import skips that row. Each such row is one
    WARNING that names the cell. A row that repeats an earlier one, with the same
    sheet, event, place, and dates, is reported for review. The number of rows with
    an event label or a place name goes to the statistics; blank rows are not
    counted.
    """
    report.stats.data_rows = sum(
        bool(cell(row, "event_label") or cell(row, "place_name")) for row in rows
    )
    first_seen: dict[tuple[str, ...], str] = {}
    for row in rows:
        event = cell(row, "event_label")
        place = cell(row, "place_name")
        if event and not place:
            report.add(
                WARNING,
                SHEETS,
                "ROW-NO-PLACE",
                "the row has an event but no place_name; the import skips it",
                value=event,
                where=use_of(row, "place_name"),
            )
        elif place and not event:
            report.add(
                WARNING,
                SHEETS,
                "ROW-NO-EVENT",
                "the row has a place but no event_label; the import skips it",
                value=place,
                where=use_of(row, "event_label"),
            )
        elif event and place:
            _check_repeat(report, row, event, place, first_seen)


def _check_repeat(
    report: Report,
    row: Mapping[Any, Any],
    event: str,
    place: str,
    first_seen: dict[tuple[str, ...], str],
) -> None:
    """Warn when ``row`` repeats an earlier row, and remember the first occurrence."""
    key = (
        str(row["name"]),
        event,
        place,
        cell(row, TIME_COLUMN),
        cell(row, "date_start"),
        cell(row, "date_end"),
    )
    if key not in first_seen:
        first_seen[key] = location_of(row)
        return
    report.add(
        WARNING,
        SHEETS,
        "ROW-REPEATED",
        "the row repeats an earlier row (same person, event, place, and dates)",
        value=event,
        where=location_of(row),
        uses=[first_seen[key], location_of(row)],
    )
