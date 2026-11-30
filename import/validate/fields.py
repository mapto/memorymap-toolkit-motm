"""Checks of the chronotopi date, coordinate, and ID fields."""

from __future__ import annotations

import re
from collections import Counter
from typing import Any, Mapping, Sequence

from rebuild_locations import coordinate_pair
from timespan import parse_date
from validate.report import VALUES, WARNING, Report
from validate.rows import DATE_COLUMNS, cell, location_of, summarize

WIKIDATA_ID = re.compile(r"(?:https?://www\.wikidata\.org/wiki/)?Q\d+")


def _check_dates(
    report: Report, row: Mapping[Any, Any], unparsed: dict[str, Counter[str]]
) -> None:
    """Count the unparseable date values of one row, and warn when its start is after its end."""
    for column in DATE_COLUMNS:
        value = cell(row, column)
        if value and parse_date(value) is None:
            unparsed[column][value] += 1
    start_text = cell(row, "date_start")
    end_text = cell(row, "date_end")
    start = parse_date(start_text) if start_text else None
    end = parse_date(end_text) if end_text else None
    if start and end and start > end:
        report.add(
            WARNING,
            VALUES,
            f"{location_of(row)}: date_start {start} is after date_end {end}",
        )


def _check_coordinates(report: Report, row: Mapping[Any, Any]) -> None:
    """Warn about a coordinate pair that is half set or outside the valid range."""
    lat = cell(row, "place_lat")
    lon = cell(row, "place_lon")
    if bool(lat) != bool(lon):
        report.add(
            WARNING,
            VALUES,
            f"{location_of(row)}: only one of place_lat and place_lon is set",
        )
    elif lat and coordinate_pair(lat, lon) is None:
        report.add(
            WARNING,
            VALUES,
            f"{location_of(row)}: coordinates {lat!r}, {lon!r} are invalid and are ignored",
        )


def _report_unparsed_dates(
    report: Report, unparsed: Mapping[str, Counter[str]]
) -> None:
    """Report, once per date column, the values that could not be parsed."""
    for column, counter in unparsed.items():
        if counter:
            report.add(
                WARNING,
                VALUES,
                f"{column}: {sum(counter.values())} values cannot be parsed as dates, "
                f"so those events lose the timespan: {summarize(counter)}",
            )


def check_fields(report: Report, rows: Sequence[Mapping[Any, Any]]) -> None:
    """Check dates, coordinates, and IDs, reporting unparseable values in aggregate.

    A date that ``parse_date`` cannot read costs the event its timespan, so the
    unparseable values are counted per column and reported in one WARNING per
    column. Within a row, a start after the end, a latitude without a longitude (or
    the reverse), and coordinates outside the valid range are each a WARNING. The
    rebuild ignores invalid coordinates. Wikidata values that are not Q-identifiers
    and GeoNames IDs that are not plain digits are counted the same way.
    """
    unparsed: dict[str, Counter[str]] = {column: Counter() for column in DATE_COLUMNS}
    qids: Counter[str] = Counter()
    geonames: Counter[str] = Counter()
    for row in rows:
        _check_dates(report, row, unparsed)
        _check_coordinates(report, row)
        qid = cell(row, "wikidata_qid")
        if qid and not WIKIDATA_ID.fullmatch(qid):
            qids[qid] += 1
        geonames_id = cell(row, "geonames_id")
        if geonames_id and not geonames_id.isdigit():
            geonames[geonames_id] += 1
    _report_unparsed_dates(report, unparsed)
    if qids:
        report.add(
            WARNING,
            VALUES,
            f"wikidata_qid: values that are not Q-identifiers: {summarize(qids)}",
        )
    if geonames:
        report.add(
            WARNING,
            VALUES,
            f"geonames_id: values that are not plain numeric IDs: {summarize(geonames)}",
        )
