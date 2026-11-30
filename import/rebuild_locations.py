"""Rebuild the location workbook from chronotopi and geospatial sources.

The rebuild is deliberately separate from the API import path. It produces a
stable workbook that can be consumed by ``locations.load_locations_db`` and
keeps the source provenance in ``coordinate_source`` while retaining every
existing workbook column. Geography is derived from the imported GO taxonomy;
addresses and descriptive source rows use their city context as the nearest
parent.

The chronotopi notebook calls ``locations.rebuild_location_workbook()``, which
delegates here, before it creates taxonomy concepts. Geocoding is slow and rate
limited, so it is done in this step, ahead of the API import. The workbook can
be inspected before anything is sent to the API.

Inputs are the existing ``locations.xlsx``, the ``*chronotop*.xlsx`` and
``metadati*.xlsx`` workbooks under ``data_root`` (by default
``data/nuove schede``), and the MAXQDA code system. The output is one sheet
named ``locations``. Rows without coordinates are never written; the rebuild
raises ``RuntimeError`` instead. The provider order is documented on
``resolve_coordinates``.

Usage, from the ``import`` folder::

    uv run python rebuild_locations.py

The default output path is the input path, so a run overwrites
``locations.xlsx``. Copy the workbook first. The script prints the summary
returned by ``rebuild_workbook``.
"""

from __future__ import annotations

from collections import Counter
from pathlib import Path

import openpyxl

from locations import (
    LOCATIONS_WORKBOOK_PATH,
    taxonomy_alias,
    taxonomy_location_parent,
    taxonomy_match_excluded,
    taxonomy_reviewed_unmapped,
    tokenize_location,
)
from rebuild_geocoding import (
    DEFAULT_GEOCODERS,
    GeocodeResult,
    Geocoders,
    resolve_coordinates,
)
from rebuild_sources import (
    SourceLocation,
    clean_value,
    coordinate_pair,
    extend_headers,
    latinize_text,
    location_key,
    merge_source_maps,
    merge_sources,
    order_output_headers,
    read_chronotopi_sources,
    read_existing_workbook,
    read_metadata_sources,
)
from taxonomy import Taxonomy, _extract_key, _label_key, load_taxonomy

# Names that tests and other scripts import from this module.
__all__ = [
    "GeocodeResult",
    "Geocoders",
    "SourceLocation",
    "location_key",
    "taxonomy_alias",
    "taxonomy_match_excluded",
]

DEFAULT_INPUT = LOCATIONS_WORKBOOK_PATH
DEFAULT_OUTPUT = DEFAULT_INPUT
DEFAULT_DATA_ROOT = Path(__file__).resolve().parents[1] / "data"
DEFAULT_TAXONOMY = DEFAULT_DATA_ROOT / "maxqda" / "MAXQDA_Code_System.mmd"
DEFAULT_WORKBOOKS_ROOT = DEFAULT_DATA_ROOT / "nuove schede"


def build_geo_paths(taxonomy: Taxonomy) -> dict[str, tuple[str, ...]]:
    """Index GO taxonomy labels by their broad-to-specific source path.

    Only occurrences whose top-level category is GO are indexed. Keys are the
    labels normalized by ``_label_key``, which ignores case, dashes, and
    underscores. Each value is the occurrence path, from the GO root down to
    the label itself. A repeated normalized label replaces the earlier entry.
    """
    paths = {}
    for occurrence in taxonomy.occurrences:
        if _label_key(_extract_key(occurrence.top_level)) != "go":
            continue
        paths[_label_key(occurrence.label)] = occurrence.path
    return paths


def _taxonomy_parent_chain(name: str, geo_paths: dict[str, tuple[str, ...]]):
    """Return the GO path that contains a location name, from broad to narrow.

    Reviewed exclusions, and names that are not in the GO taxonomy, give an
    empty list. A reviewed parent hint is used when its label has a GO path, so
    the location is placed under that parent. Otherwise a name that is itself a
    GO label gets only its ancestors, while a reviewed alias gets the full path,
    which ends with the canonical label.
    """
    if taxonomy_match_excluded(name):
        return []
    canonical = taxonomy_alias(name)
    parent_label = taxonomy_location_parent(canonical) or taxonomy_location_parent(name)
    if parent_label:
        parent_path = _geo_path_for(taxonomy_alias(parent_label), geo_paths)
        if parent_path:
            return list(parent_path)
    path = _geo_path_for(canonical, geo_paths)
    if not path:
        return []
    if _label_key(canonical) == _label_key(name):
        return list(path[:-1])
    return list(path)


def _geo_path_for(label: str, geo_paths: dict[str, tuple[str, ...]]):
    """Find a GO path using exact or Latin-transliterated label keys.

    The exact normalized key is tried first. If it fails, the label and every
    GO label are transliterated and casefolded, so a spelling such as
    ``Gießen`` matches ``Giessen``. Returns the first match, or None.
    """
    path = geo_paths.get(_label_key(label))
    if path:
        return path
    latin_key = latinize_text(label).casefold()
    return next(
        (
            path
            for candidate, path in geo_paths.items()
            if latinize_text(candidate).casefold() == latin_key
        ),
        None,
    )


def _first_geo_path(
    candidates: list[str], geo_paths: dict[str, tuple[str, ...]]
) -> str | None:
    """Return the joined GO path of the first candidate that has one, or None.

    Each candidate is resolved through ``taxonomy_alias`` before the lookup.
    Empty candidates are not skipped here, so callers filter them when needed.
    """
    for candidate in candidates:
        path = _geo_path_for(taxonomy_alias(candidate), geo_paths)
        if path:
            return " > ".join(path)
    return None


def _context_candidates(source: SourceLocation | None, record: dict) -> list[str]:
    """Return source details, then the existing ``super_region``, as candidates."""
    candidates = list(source.details) if source else []
    existing_parent = clean_value(record.get("super_region"))
    if existing_parent:
        candidates.append(existing_parent)
    return candidates


def _address_names(address: dict) -> list[str]:
    """Return the non-empty city, town, village, municipality, state, and country.

    The order matches the order in which ``wider_region_for`` tries them.
    """
    keys = ("city", "town", "village", "municipality", "state", "country")
    return [value for value in (address.get(key) for key in keys) if value]


def wider_region_for(
    name: str,
    record: dict,
    source: SourceLocation | None,
    geo_paths: dict[str, tuple[str, ...]],
    address: dict,
) -> str:
    """Return broad-to-nearest containment for a location row.

    The first step that produces a path wins. The steps are the path from
    ``_taxonomy_parent_chain``; the longest GO label that occurs in the
    normalized name; the source details and the existing ``super_region``, each
    passed through the alias table; and the address parts from geocoding. If no
    address part is a GO label, the path is the GO root followed by the address
    parts, which can include names outside the taxonomy. Source details form a
    set, so when several of them match, the one tried first can differ between
    runs. Returns an empty string when no step matches.
    """
    exact = _taxonomy_parent_chain(name, geo_paths)
    if exact:
        return " > ".join(exact)

    normalized_name = _label_key(name)
    embedded_candidates = [
        (label, path)
        for label, path in geo_paths.items()
        if label and label in normalized_name
    ]
    embedded = max(embedded_candidates, key=lambda item: len(item[0]), default=None)
    if embedded:
        return " > ".join(embedded[1])

    found = _first_geo_path(_context_candidates(source, record), geo_paths)
    if found is not None:
        return found

    names = _address_names(address)
    found = _first_geo_path(names, geo_paths)
    if found is not None:
        return found
    if names:
        return " > ".join(["GO – geographischer Ort", *reversed(names)])
    return ""


def rebuild_workbook(
    input_path: Path = DEFAULT_INPUT,
    output_path: Path = DEFAULT_OUTPUT,
    data_root: Path = DEFAULT_WORKBOOKS_ROOT,
    taxonomy_path: Path = DEFAULT_TAXONOMY,
    *,
    geocoders: Geocoders = DEFAULT_GEOCODERS,
) -> dict[str, int]:
    """Rebuild the workbook and raise if any retained row lacks coordinates.

    Reads the existing rows from ``input_path``, adds the chronotopi and
    metadati evidence under ``data_root``, and resolves coordinates and
    containment against the GO taxonomy at ``taxonomy_path``. The result is
    written to ``output_path`` as one sheet named ``locations``. The default
    output is the input path, so the file is overwritten. The existing rows are
    read into memory before the file is saved. Network calls go through the
    ``geocoders`` and the GeoNames and Wikidata helpers. Nothing is sent to
    the Memory Map API.

    Returns:
        Counts with the keys ``rows`` (rows written), ``dropped`` (rows with no
        usable name or reviewed as non-locations), and ``coordinates_<source>``
        for each coordinate provenance label.

    Raises:
        RuntimeError: When a row cannot be geocoded, or the output would be
            empty or hold invalid coordinates. Nothing is written in that case.
        ValueError: When the input has no ``super_region`` column.
    """
    headers, existing = read_existing_workbook(input_path)
    sources = read_chronotopi_sources(data_root)
    merge_source_maps(sources, read_metadata_sources(data_root))
    headers = extend_headers(headers, sources)
    merged = merge_sources(headers, existing, sources)
    taxonomy = load_taxonomy(taxonomy_path)
    geo_paths = build_geo_paths(taxonomy)
    headers = order_output_headers(headers)

    output_rows = []
    dropped = 0
    source_counts = Counter()
    for key in sorted(
        merged, key=lambda item: clean_value(merged[item].get("location")).casefold()
    ):
        record = merged[key]
        name = clean_value(record.get("location"))
        if not name or taxonomy_reviewed_unmapped(name):
            dropped += 1
            continue
        source = sources.get(key)
        resolved = resolve_coordinates(
            name, record, source, geocoders=geocoders, geo_paths=geo_paths
        )
        coordinates = resolved.coordinates
        coordinate_source = resolved.provenance
        address = resolved.address
        record["lat"], record["long"] = coordinates
        record["bag_of_words"] = " ".join(sorted(tokenize_location(name)))
        if not wider_region_for(name, record, source, geo_paths, address):
            try:
                address = geocoders.reverse_nominatim(coordinates)
            except Exception:
                address = {}
        wider = wider_region_for(name, record, source, geo_paths, address)
        record["wider_region"] = wider
        record["super_region"] = latinize_text(wider.split(" > ")[-1]) if wider else ""
        record["coordinate_source"] = coordinate_source
        for header in headers:
            record.setdefault(header, "")
        output_rows.append(record)
        source_counts[coordinate_source] += 1

    if not output_rows or any(
        not coordinate_pair(row.get("lat"), row.get("long")) for row in output_rows
    ):
        raise RuntimeError(
            "Rebuilt workbook still contains rows without valid coordinates"
        )

    workbook = openpyxl.Workbook()
    sheet = workbook.active
    sheet.title = "locations"
    sheet.append(headers)
    for record in output_rows:
        sheet.append([record.get(header, "") for header in headers])
    workbook.save(output_path)
    return {
        "rows": len(output_rows),
        "dropped": dropped,
        **{f"coordinates_{key}": value for key, value in sorted(source_counts.items())},
    }


if __name__ == "__main__":
    print(rebuild_workbook())
