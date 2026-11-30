"""Read location sources from workbooks and merge them into one record per place.

``rebuild_locations`` uses these helpers first: it reads the existing
``locations.xlsx``, collects the places named in the chronotopi and metadati
workbooks, merges the duplicates by normalized key, and orders the output
columns. Nothing here geocodes or touches the taxonomy.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import openpyxl
import pandas as pd
from unidecode import unidecode

from locations import (
    extract_geonames_id,
    normalize_location,
    taxonomy_alias,
    taxonomy_reviewed_unmapped,
)
from utils import extract_url_map

BASE_COLUMNS = (
    "location",
    "bag_of_words",
    "super_region",
    "lat",
    "long",
    "label",
    "www.geonames.org",
    "www.wikidata.org",
)

DERIVED_COLUMNS = ("wider_region", "coordinate_source")


@dataclass
class SourceLocation:
    """Hold merged source evidence for one normalized location name.

    One instance is built per ``location_key`` by the ``read_*_sources``
    functions and combined by ``merge_source_maps``. Coordinates, GeoNames and
    Wikidata IDs, place details, and categories are collected in lists or sets,
    so repeated mentions accumulate. URLs are keyed by host. ``name`` is the
    display name from the first row seen. ``resolve_coordinates`` and
    ``wider_region_for`` use this evidence to place the location.
    """

    name: str
    direct_coordinates: list[tuple[float, float]] = field(default_factory=list)
    geonames_ids: set[str] = field(default_factory=set)
    wikidata_ids: set[str] = field(default_factory=set)
    details: set[str] = field(default_factory=set)
    categories: set[str] = field(default_factory=set)
    urls: dict[str, str] = field(default_factory=dict)


def clean_value(value) -> str:
    value = str(value or "").strip()
    return "" if value.lower() in {"nan", "none"} else value


def latinize_text(value: str) -> str:
    """Transliterate a region label so the exported value uses Latin text.

    Used to write ``super_region`` and to compare labels in ``_geo_path_for``.
    ``wider_region`` keeps the unmodified taxonomy path. Blank, ``nan``, and
    ``none`` inputs return an empty string.
    """
    return " ".join(unidecode(clean_value(value)).split())


def location_key(value: str) -> str:
    """Normalize punctuation and uncertain suffixes for source merging.

    The key identifies one location across workbook rows and source evidence.
    It drops a trailing ``?``, applies the reviewed aliases from
    ``taxonomy_alias``, and then uses ``normalize_location`` to lowercase, strip
    punctuation, and sort the words. Names that differ only in those respects,
    or by a reviewed alias, therefore share one key.
    """
    cleaned = clean_value(value).rstrip("?").strip()
    cleaned = taxonomy_alias(cleaned)
    return normalize_location(cleaned)


def coordinate_pair(latitude, longitude) -> tuple[float, float] | None:
    """Return a validated ``(lat, lon)`` float pair, or None when invalid.

    Accepts numbers or numeric strings, because spreadsheet cells and geocoder
    responses supply either. Non-numeric values, NaN, and coordinates outside
    -90 to 90 (latitude) or -180 to 180 (longitude) return None, so invalid
    values never reach the workbook. ``validate`` uses this check to
    report bad coordinates in the existing workbook.
    """
    try:
        latitude = float(latitude)
        longitude = float(longitude)
    except (TypeError, ValueError):
        return None
    if not (-90 <= latitude <= 90 and -180 <= longitude <= 180):
        return None
    return latitude, longitude


def read_existing_workbook(path: Path) -> tuple[list[str], dict[str, dict]]:
    """Read meaningful existing rows while retaining all workbook columns.

    Opens the active sheet of ``path`` read-only, with cached cell values.
    Rows with no location name, rows whose location cell is a URL, and rows
    naming a reviewed non-location are skipped. The rest are keyed by
    ``location_key``, so curated values and URL columns survive when
    ``merge_sources`` combines them with source evidence. If two rows share a
    key, the later row replaces the earlier one. ``validate`` also uses
    this function to list the names already in the workbook.

    Returns:
        The cleaned header names in column order, and a mapping from location
        key to the full row, with each header mapped to its cell value.
    """
    workbook = openpyxl.load_workbook(path, read_only=True, data_only=True)
    sheet = workbook.active
    headers = [
        clean_value(sheet.cell(1, column).value)
        for column in range(1, sheet.max_column + 1)
    ]
    records = {}
    for values in sheet.iter_rows(min_row=2, values_only=True):
        record = {header: value for header, value in zip(headers, values)}
        name = clean_value(record.get("location"))
        if not name or name.startswith("http") or taxonomy_reviewed_unmapped(name):
            continue
        records[location_key(name)] = record
    return headers, records


def _header_row(path: Path, sheet_name: str) -> int | None:
    """Return the zero-based row index of the ``event_label`` header, if any.

    Chronotopi sheets have title rows above the header. Instead of a per-sheet
    skip count, such as the skip table in ``chronotopi.ipynb``, this searches
    the first 12 rows for an ``event_label`` cell. Returns None when no row
    matches, and the caller then skips the sheet.
    """
    preview = pd.read_excel(path, sheet_name=sheet_name, header=None, nrows=12)
    for row_number, (_, row) in enumerate(preview.iterrows()):
        values = {clean_value(value) for value in row if pd.notna(value)}
        if "event_label" in values:
            return row_number
    return None


def _add_url(urls: dict[str, str], value: str) -> None:
    for host, url in extract_url_map(value)[0].items():
        if host and url:
            urls[host] = url


def _read_chronotopi_frame(path: Path, sheet_name: str) -> pd.DataFrame | None:
    """Return the place rows of one chronotopi sheet, or None when it is not usable.

    A usable sheet has an ``event_label`` header within the first 12 rows and a
    ``place_name`` column. The caller skips sheets that fail either check.
    """
    header = _header_row(path, sheet_name)
    if header is None:
        return None
    frame = pd.read_excel(path, sheet_name=sheet_name, header=header)
    if "place_name" not in frame.columns:
        return None
    return frame


def _add_chronotopi_row(sources: dict[str, SourceLocation], row: pd.Series) -> None:
    """Merge one chronotopi place row into the entry for its location key.

    Rows with no name, or with a reviewed non-location name, are ignored. The
    entry is created from the first row seen, and later rows add coordinates,
    identifiers, details, categories, and URLs to it.
    """
    name = clean_value(row.get("place_name"))
    if not name or taxonomy_reviewed_unmapped(name):
        return
    key = location_key(name)
    source = sources.setdefault(key, SourceLocation(name=name.rstrip("?").strip()))
    coordinates = coordinate_pair(
        clean_value(row.get("place_lat")), clean_value(row.get("place_lon"))
    )
    if coordinates:
        source.direct_coordinates.append(coordinates)
    geonames_id = extract_geonames_id(clean_value(row.get("geonames_id")))
    if geonames_id:
        source.geonames_ids.add(geonames_id)
    wikidata_id = clean_value(row.get("wikidata_qid")) or None
    if wikidata_id:
        source.wikidata_ids.add(wikidata_id)
    detail = clean_value(row.get("place_detail"))
    if detail:
        source.details.add(detail.rstrip("?").strip())
    category = clean_value(row.get("place_category"))
    if category:
        source.categories.update(
            part.strip() for part in category.splitlines() if part.strip()
        )
    _add_url(source.urls, clean_value(row.get("external_links")))


def _read_chronotopi_workbook(path: Path, sources: dict[str, SourceLocation]) -> None:
    """Add the place rows of every usable sheet in one chronotopi workbook.

    A workbook that cannot be opened is skipped without a message. Sheets whose
    names start with an underscore are skipped.
    """
    try:
        workbook = pd.ExcelFile(path)
    except Exception:
        return
    for sheet_name in workbook.sheet_names:
        if sheet_name.startswith("_"):
            continue
        frame = _read_chronotopi_frame(path, sheet_name)
        if frame is None:
            continue
        for _, row in frame.iterrows():
            _add_chronotopi_row(sources, row)


def read_chronotopi_sources(data_root: Path) -> dict[str, SourceLocation]:
    """Collect coordinates, identifiers, context, and URLs from chronotopi.

    Chronotopi rows hold the coordinates that ``resolve_coordinates`` tries
    first. Every ``*chronotop*.xlsx`` under ``data_root`` is read in sorted
    order. Sheets whose names start with an underscore are skipped, as are
    sheets without an ``event_label`` header or a ``place_name`` column. Each
    place row adds to the entry for its ``location_key``. Reviewed
    non-locations are ignored, and a workbook that cannot be opened is skipped
    without a message. Returns the entries keyed by ``location_key``.
    """
    sources: dict[str, SourceLocation] = {}
    for path in sorted(data_root.rglob("*chronotop*.xlsx")):
        _read_chronotopi_workbook(path, sources)
    return sources


def read_metadata_sources(data_root: Path) -> dict[str, SourceLocation]:
    """Collect birth-place evidence from all metadata workbooks.

    Each ``metadati*.xlsx`` under ``data_root`` is parsed with
    ``metadati.read_person_record``. The birth place name keys the entry, and
    its coordinates, Wikidata ID, and regions are merged into it as direct
    coordinates, identifiers, and details. Files that fail to parse, records
    without a birth place name, and reviewed non-locations are skipped
    silently. Returns the entries keyed by ``location_key``.
    """
    from metadati import read_person_record

    sources: dict[str, SourceLocation] = {}
    for path in sorted(data_root.rglob("metadati*.xlsx")):
        try:
            record = read_person_record(path)
        except Exception:
            continue
        birth_place = record.birth_place
        name = clean_value(birth_place.get("name"))
        if not name or taxonomy_reviewed_unmapped(name):
            continue
        key = location_key(name)
        source = sources.setdefault(key, SourceLocation(name=name))
        coordinates = birth_place.get("coordinates") or {}
        pair = coordinate_pair(coordinates.get("lat"), coordinates.get("lon"))
        if pair:
            source.direct_coordinates.append(pair)
        wikidata_id = clean_value(birth_place.get("wikidata_id"))
        if wikidata_id:
            source.wikidata_ids.add(wikidata_id)
        source.details.update(
            clean_value(region)
            for region in birth_place.get("regions", [])
            if clean_value(region)
        )
    return sources


def merge_source_maps(
    target: dict[str, SourceLocation], extra: dict[str, SourceLocation]
) -> None:
    """Merge source evidence from another import source into the location map.

    ``target`` is changed in place, and nothing is returned. A key that is new
    to ``target`` takes the ``SourceLocation`` from ``extra`` without copying
    it, so ``extra`` should not be reused. For a key already present, coordinates,
    identifiers, details, and categories are added, and a URL host from
    ``extra`` replaces the same host in ``target``. ``rebuild_workbook`` uses
    this to add metadati birth places to the chronotopi evidence.
    """
    for key, source in extra.items():
        if key not in target:
            target[key] = source
            continue
        current = target[key]
        current.direct_coordinates.extend(source.direct_coordinates)
        current.geonames_ids.update(source.geonames_ids)
        current.wikidata_ids.update(source.wikidata_ids)
        current.details.update(source.details)
        current.categories.update(source.categories)
        current.urls.update(source.urls)


def merge_sources(
    headers: list[str], existing: dict[str, dict], sources: dict[str, SourceLocation]
) -> dict[str, dict]:
    """Union existing workbook metadata with chronotopi source evidence.

    Returns a new mapping from location key to row dict; the input rows are
    copied, not changed. A source with no workbook row gets one, with every
    header set to an empty string. Source evidence only fills blanks, such as
    a missing GeoNames or Wikidata URL, an empty URL column, or a missing
    name. A label that is empty or a bare URL is replaced by the source
    categories.
    """
    merged = {key: dict(record) for key, record in existing.items()}
    for key, source in sources.items():
        record = merged.setdefault(key, {header: "" for header in headers})
        record.setdefault("location", source.name)
        if not clean_value(record.get("location")):
            record["location"] = source.name
        if source.geonames_ids and not clean_value(record.get("www.geonames.org")):
            record["www.geonames.org"] = (
                f"https://www.geonames.org/{sorted(source.geonames_ids)[0]}"
            )
        if source.wikidata_ids and not clean_value(record.get("www.wikidata.org")):
            record["www.wikidata.org"] = (
                f"https://www.wikidata.org/wiki/{sorted(source.wikidata_ids)[0]}"
            )
        for host, url in source.urls.items():
            if host not in record or not clean_value(record.get(host)):
                record[host] = url
        if source.categories:
            current_label = clean_value(record.get("label"))
            if not current_label or current_label.startswith("http"):
                record["label"] = ",".join(sorted(source.categories))
    return merged


def extend_headers(headers: list[str], sources: dict[str, SourceLocation]) -> list[str]:
    """Retain existing columns and append new URL hosts found in chronotopi.

    Existing columns keep their positions. Each URL host in ``sources`` that is
    not yet a column is appended, in order of first appearance. A new list is
    returned, and ``headers`` is not changed. ``rebuild_workbook`` calls this
    before merging rows, so every URL host gets a column.
    """
    extended = list(headers)
    for source in sources.values():
        for host in source.urls:
            if host not in extended:
                extended.append(host)
    return extended


def order_output_headers(headers: list[str]) -> list[str]:
    """Place derived geography columns directly after ``super_region``.

    ``wider_region`` and ``coordinate_source`` are removed from their current
    positions and inserted right after ``super_region``, which keeps the
    geography columns together. Other columns keep their order. Raises
    ``ValueError`` when ``super_region`` is not among ``headers``.
    """
    ordered = [header for header in headers if header not in DERIVED_COLUMNS]
    insert_at = ordered.index("super_region") + 1
    return ordered[:insert_at] + list(DERIVED_COLUMNS) + ordered[insert_at:]
