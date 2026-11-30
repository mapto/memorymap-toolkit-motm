"""Resolve location coordinates from direct values, identifiers, and geocoders.

``resolve_coordinates`` tries the providers in a fixed order and records which
one answered, so ``rebuild_locations`` can write the provenance into
``coordinate_source``. The geocoders are passed in as a ``Geocoders`` value, so
tests replace them without network access.
"""

from __future__ import annotations

import time
from collections import Counter
from dataclasses import dataclass, field
from typing import Callable

import requests

from locations import (
    extract_geonames_coordinates,
    extract_geonames_id,
    extract_wikidata_coordinates,
    query_geocoder,
    taxonomy_query_override,
)
from rebuild_sources import SourceLocation, clean_value, coordinate_pair
from taxonomy import _label_key
from utils import extract_id_from_url


def choose_direct_coordinates(source: SourceLocation) -> tuple[float, float] | None:
    """Pick the most frequent direct coordinate pair for a location.

    Pairs are rounded to six decimal places before they are counted, so float
    noise compares equal. Taking the most frequent pair keeps one outlying row
    from deciding the position. Returns None when the source has no direct
    coordinates.
    """
    if not source.direct_coordinates:
        return None
    rounded = Counter(
        (round(lat, 6), round(lon, 6)) for lat, lon in source.direct_coordinates
    )
    return rounded.most_common(1)[0][0]


def source_ids(
    record: dict, source: SourceLocation | None
) -> tuple[str | None, str | None]:
    """Return the GeoNames and Wikidata IDs to try for a location.

    IDs already in the workbook's ``www.geonames.org`` and ``www.wikidata.org``
    columns come first. When the workbook has none, the first ID in sorted
    order from the source evidence is used. Either element may be None. The
    IDs feed the lookups in ``resolve_coordinates``.
    """
    geonames_url = clean_value(record.get("www.geonames.org"))
    wikidata_url = clean_value(record.get("www.wikidata.org"))
    geonames_id = extract_geonames_id(geonames_url)
    wikidata_id = extract_id_from_url(wikidata_url)
    if source:
        geonames_id = geonames_id or next(iter(sorted(source.geonames_ids)), None)
        wikidata_id = wikidata_id or next(iter(sorted(source.wikidata_ids)), None)
    return geonames_id, wikidata_id


def build_query(
    name: str,
    source: SourceLocation | None,
    record: dict,
    geo_paths: dict[str, tuple[str, ...]] | None = None,
) -> str:
    """Build the geocoder query for a location, adding context when available.

    A reviewed query override for the exact label takes precedence. When
    ``geo_paths`` is given, a name that is already a GO label is returned
    unchanged. Otherwise the first source detail in sorted order is used as
    context if it is under 80 characters and is not a URL. If it is not, the
    workbook's ``super_region`` is used unless it is a GO root label. The
    context is appended with ``Germany`` to help the geocoder choose the place.
    Without context, the bare name is returned.
    """
    override = taxonomy_query_override(name)
    if override is not None:
        return override
    if geo_paths:
        normalized_name = _label_key(name)
        if normalized_name in geo_paths:
            return name
    context = (
        next(iter(sorted(source.details)), "") if source and source.details else ""
    )
    if context and len(context) < 80 and not context.startswith("http"):
        return f"{name}, {context}, Germany"
    existing_parent = clean_value(record.get("super_region"))
    if existing_parent and not existing_parent.startswith("GO –"):
        return f"{name}, {existing_parent}, Germany"
    return name


def geocode_nominatim(
    query: str, *, request_get: Callable = requests.get, delay: float = 1.1
):
    """Geocode a query with Nominatim and return coordinates and address parts.

    This is the external OpenStreetMap geocoder. ``resolve_coordinates`` calls
    it when the local geocoder returns no usable coordinates. Each call makes
    one HTTP request with an identifying User-Agent and a 20-second timeout.
    HTTP errors are not caught, so they stop the rebuild. The function sleeps
    ``delay`` seconds after a non-empty response, and not after an empty one.
    ``request_get`` can be replaced in tests.

    Returns:
        ``{"coordinates": (lat, lon), "address": {...}}``, or None when there
        is no result or the result has no valid coordinates.
    """
    response = request_get(
        "https://nominatim.openstreetmap.org/search",
        params={"format": "jsonv2", "addressdetails": 1, "limit": 1, "q": query},
        headers={"User-Agent": "memorymap-toolkit/1.0"},
        timeout=20,
    )
    response.raise_for_status()
    results = response.json()
    if not results:
        return None
    time.sleep(delay)
    result = results[0]
    coordinates = coordinate_pair(result.get("lat"), result.get("lon"))
    if not coordinates:
        return None
    return {"coordinates": coordinates, "address": result.get("address", {})}


def reverse_geocode_nominatim(
    coordinates: tuple[float, float],
    *,
    request_get: Callable = requests.get,
    delay: float = 1.1,
):
    """Reverse-geocode coordinates to recover city/country containment.

    ``rebuild_workbook`` calls this only when the containment for a row is still
    empty after the taxonomy, context, and forward address checks. It returns
    the Nominatim ``address`` dictionary, such as city, state, or country. The
    function sleeps ``delay`` seconds after each successful response. Errors
    propagate, and the caller treats them as an empty address. ``request_get``
    can be replaced in tests.
    """
    latitude, longitude = coordinates
    response = request_get(
        "https://nominatim.openstreetmap.org/reverse",
        params={
            "format": "jsonv2",
            "addressdetails": 1,
            "lat": latitude,
            "lon": longitude,
        },
        headers={"User-Agent": "memorymap-toolkit/1.0"},
        timeout=20,
    )
    response.raise_for_status()
    time.sleep(delay)
    return response.json().get("address", {})


@dataclass(frozen=True)
class Geocoders:
    """Bundle the external geocoders used by the rebuild.

    ``own_geocoder`` is the local geocoder, ``nominatim`` geocodes a query to
    coordinates and an address, and ``reverse_nominatim`` maps coordinates to
    an address. The defaults are the live services. Tests pass replacements.
    """

    own_geocoder: Callable = query_geocoder
    nominatim: Callable = geocode_nominatim
    reverse_nominatim: Callable = reverse_geocode_nominatim


DEFAULT_GEOCODERS = Geocoders()


@dataclass(frozen=True)
class GeocodeResult:
    """Coordinates for one location and the source that supplied them.

    ``coordinates`` is the ``(lat, lon)`` pair. ``provenance`` is the label that
    ends up in ``coordinate_source``, such as ``own-geocoder``, ``nominatim``,
    ``geonames``, or ``wikidata``. ``address`` is the Nominatim address
    dictionary, and it is empty for the other sources.
    """

    coordinates: tuple[float, float]
    provenance: str
    address: dict = field(default_factory=dict)


def _geocode_query(query: str, geocoders: Geocoders) -> GeocodeResult | None:
    """Try the local geocoder, then Nominatim, for one query.

    Returns a ``GeocodeResult``, or None when neither geocoder gives valid
    coordinates.
    """
    own = geocoders.own_geocoder(query)
    pair = coordinate_pair(own.get("lat"), own.get("long")) if own else None
    if pair:
        return GeocodeResult(pair, "own-geocoder")
    result = geocoders.nominatim(query)
    if result:
        return GeocodeResult(
            result["coordinates"], "nominatim", result.get("address", {})
        )
    return None


def _lookup_coordinates(lookup: Callable, url: str) -> tuple[float, float] | None:
    """Return valid coordinates from a GeoNames or Wikidata lookup, or None.

    An exception raised by ``lookup`` is ignored, so a failed lookup falls
    through to the next source.
    """
    try:
        coordinates = lookup(url)
    except Exception:
        coordinates = None
    if not coordinates:
        return None
    return coordinate_pair(coordinates.get("lat"), coordinates.get("long"))


def _identifier_coordinates(
    geonames_id: str | None, wikidata_id: str | None
) -> GeocodeResult | None:
    """Look up coordinates by GeoNames ID, then by Wikidata ID.

    Returns a ``GeocodeResult`` labelled ``geonames`` or ``wikidata``, or None
    when neither lookup gives valid coordinates.
    """
    if geonames_id:
        pair = _lookup_coordinates(
            extract_geonames_coordinates, f"https://www.geonames.org/{geonames_id}"
        )
        if pair:
            return GeocodeResult(pair, "geonames")
    if wikidata_id:
        pair = _lookup_coordinates(
            extract_wikidata_coordinates, f"https://www.wikidata.org/wiki/{wikidata_id}"
        )
        if pair:
            return GeocodeResult(pair, "wikidata")
    return None


def resolve_coordinates(
    name: str,
    record: dict,
    source: SourceLocation | None,
    *,
    geocoders: Geocoders = DEFAULT_GEOCODERS,
    geo_paths: dict[str, tuple[str, ...]] | None = None,
) -> GeocodeResult:
    """Resolve coordinates in source-priority order and return provenance.

    Direct and identifier-based sources come before the network geocoders,
    which are slower and rate limited. The order is: direct source coordinates
    (chronotopi, or metadati birth places); for a reviewed query override, the
    local geocoder and then Nominatim; GeoNames and Wikidata by the IDs from
    ``source_ids``; then the local geocoder and Nominatim with the query from
    ``build_query``. ``geocoders`` supplies the two geocoders. A failed GeoNames
    or Wikidata lookup is ignored. The function writes no files.

    Returns:
        A ``GeocodeResult``. Its ``coordinates`` are the ``(lat, lon)`` pair, and
        its ``provenance`` is the label for ``coordinate_source``: ``chronotopi``
        for any direct source coordinates, otherwise ``own-geocoder``,
        ``nominatim``, ``geonames``, or ``wikidata``. Its ``address`` is the
        Nominatim address dictionary, which is empty unless Nominatim supplied
        the coordinates.

    Raises:
        RuntimeError: When no source yields valid coordinates.
    """
    direct = choose_direct_coordinates(source) if source else None
    if direct:
        return GeocodeResult(direct, "chronotopi")

    query = build_query(name, source, record, geo_paths)
    if taxonomy_query_override(name) is not None:
        found = _geocode_query(query, geocoders)
        if found:
            return found

    geonames_id, wikidata_id = source_ids(record, source)
    found = _identifier_coordinates(geonames_id, wikidata_id)
    if found:
        return found

    found = _geocode_query(query, geocoders)
    if found:
        return found
    raise RuntimeError(f"No coordinates found for {name!r} using {query!r}")
