"""Checks of the chronotopi date, coordinate, and ID fields."""

from __future__ import annotations

import re
from typing import Any, Mapping, Sequence

from rebuild_locations import coordinate_pair
from timespan import parse_date
from validate.report import VALUES, WARNING, Report
from validate.rows import DATE_COLUMNS, cell, location_of, use_of

WIKIDATA_ID = re.compile(r"(?:https?://www\.wikidata\.org/wiki/)?Q\d+")
Uses = dict[str, list[str]]


def _check_dates(
    report: Report, row: Mapping[Any, Any], unparsed: Mapping[str, Uses]
) -> None:
    """Collect the unparseable date cells of one row, and warn when its start is after its end."""
    for column in DATE_COLUMNS:
        value = cell(row, column)
        if value and parse_date(value) is None:
            unparsed[column].setdefault(value, []).append(use_of(row, column))
    start_text = cell(row, "date_start")
    end_text = cell(row, "date_end")
    start = parse_date(start_text) if start_text else None
    end = parse_date(end_text) if end_text else None
    if start and end and start > end:
        report.add(
            WARNING,
            VALUES,
            "DATE-ORDER",
            "date_start is after date_end",
            value=f"{start} > {end}",
            where=location_of(row),
        )


def _check_coordinates(report: Report, row: Mapping[Any, Any]) -> None:
    """Warn about a coordinate pair that is half set or outside the valid range."""
    lat = cell(row, "place_lat")
    lon = cell(row, "place_lon")
    value = f"place_lat={lat!r}, place_lon={lon!r}"
    if bool(lat) != bool(lon):
        report.add(
            WARNING,
            VALUES,
            "COORD-HALF-SET",
            "only one of place_lat and place_lon is set",
            value=value,
            where=location_of(row),
        )
    elif lat and coordinate_pair(lat, lon) is None:
        report.add(
            WARNING,
            VALUES,
            "COORD-INVALID",
            "the coordinates are invalid and are ignored",
            value=value,
            where=location_of(row),
        )


def _report_uses(
    report: Report, code: str, reason: str, uses: Mapping[str, Sequence[str]]
) -> None:
    """Add one WARNING for each distinct value, listing every cell that holds it."""
    for value in sorted(uses):
        report.add(WARNING, VALUES, code, reason, value=value, uses=uses[value])


def check_fields(report: Report, rows: Sequence[Mapping[Any, Any]]) -> None:
    """Check dates, coordinates, and IDs, with one finding per distinct bad value.

    A date that ``parse_date`` cannot read costs the event its timespan, so each
    distinct unparseable value is one WARNING that lists its cells. Within a row, a
    start after the end, a latitude without a longitude (or the reverse), and
    coordinates outside the valid range are each a WARNING. The rebuild ignores
    invalid coordinates. Wikidata values that are not Q-identifiers and GeoNames
    IDs that are not plain digits are listed the same way as dates.
    """
    unparsed: dict[str, Uses] = {column: {} for column in DATE_COLUMNS}
    qids: Uses = {}
    geonames: Uses = {}
    for row in rows:
        _check_dates(report, row, unparsed)
        _check_coordinates(report, row)
        qid = cell(row, "wikidata_qid")
        if qid and not WIKIDATA_ID.fullmatch(qid):
            qids.setdefault(qid, []).append(use_of(row, "wikidata_qid"))
        geonames_id = cell(row, "geonames_id")
        if geonames_id and not geonames_id.isdigit():
            geonames.setdefault(geonames_id, []).append(use_of(row, "geonames_id"))
    for uses in unparsed.values():
        _report_uses(
            report,
            "DATE-UNPARSED",
            "the value cannot be parsed as a date, so the event loses its timespan",
            uses,
        )
    _report_uses(report, "QID-INVALID", "not a Wikidata Q-identifier", qids)
    _report_uses(report, "GEONAMES-INVALID", "not a plain numeric GeoNames ID", geonames)
