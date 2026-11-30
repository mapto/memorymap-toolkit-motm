"""Row and cell helpers for reading and merging the locations workbook.

``locations.db`` loads and saves the workbook through these functions. They work
on one openpyxl worksheet at a time and never touch the in-memory database, so
they can be read and tested apart from it. ``_record_from_row`` builds a database
record from a row, and the ``_merge_*`` and ``_append_*`` functions write a record
into the sheet without replacing values already there.
"""

from locations.geo import extract_geonames_id
from locations.names import normalize_location
from utils import extract_id_from_url, is_empty


def _header_columns(ws):
    """Map each stripped header in row 1 of ``ws`` to its 1-indexed column number."""
    return {
        str(ws.cell(1, column).value or "").strip(): column
        for column in range(1, ws.max_column + 1)
    }


def _cell_value(ws, headers, row, field, default=""):
    """Return the value of the column named ``field`` in ``row``, or ``default`` when that column is absent."""
    column = headers.get(field)
    return ws.cell(row, column).value if column else default


def _extra_urls_after_geonames(ws, headers, row):
    """Collect every populated workbook column after the GeoNames column.

    Columns to the right of ``www.geonames.org`` hold extra source URLs, such as
    Wikidata links and archive pages. Blank cells and the strings ``nan`` and
    ``none`` are skipped. Returns a dict from header to URL for this row, or an
    empty dict when the GeoNames column is absent.
    """
    geonames_column = headers.get("www.geonames.org")
    if geonames_column is None:
        return {}
    extra_urls = {}
    for column in range(geonames_column + 1, ws.max_column + 1):
        header = str(ws.cell(1, column).value or "").strip()
        value = str(ws.cell(row, column).value or "").strip()
        if header and value and value.lower() not in {"nan", "none"}:
            extra_urls[header] = value
    return extra_urls


def _record_from_row(ws, headers, row, name):
    """Build the ``_locations_db`` record for workbook row ``row``, whose ``location`` cell is ``name``."""
    wikidata_url = str(_cell_value(ws, headers, row, "www.wikidata.org") or "").strip()
    geonames_url = str(_cell_value(ws, headers, row, "www.geonames.org") or "").strip()
    return {
        "name": str(name).strip(),
        "lat": _cell_value(ws, headers, row, "lat"),
        "long": _cell_value(ws, headers, row, "long"),
        "label": str(_cell_value(ws, headers, row, "label") or "").strip(),
        "wider_region": str(
            _cell_value(ws, headers, row, "wider_region") or ""
        ).strip(),
        "coordinate_source": str(
            _cell_value(ws, headers, row, "coordinate_source") or ""
        ).strip(),
        "wikidata_id": extract_id_from_url(wikidata_url),
        "geonames_id": extract_geonames_id(geonames_url),
        "wikidata_url": wikidata_url if wikidata_url and wikidata_url != "nan" else "",
        "geonames_url": geonames_url if geonames_url and geonames_url != "nan" else "",
        "extra_url": _extra_urls_after_geonames(ws, headers, row),
    }


def _extra_url_mapping(value):
    """Normalize extra_url to a mapping of workbook headers to URL values.

    Each record keeps its extra URLs keyed by workbook header, so a value written
    back must go to the column with that header. Accepted shapes are a dict keyed
    by header (as ``load_locations_db`` builds), a list or tuple whose entries are
    named ``extra_url_1``, ``extra_url_2``, and so on by position, and a single
    value stored under ``extra_url``. Blank entries are dropped, and blank input
    gives an empty dict. Used by ``save_locations_db``.
    """
    if isinstance(value, dict):
        return {
            str(header).strip(): str(url).strip()
            for header, url in value.items()
            if str(header).strip() and not is_empty(url)
        }
    if isinstance(value, (list, tuple)):
        return {
            f"extra_url_{index + 1}": str(url).strip()
            for index, url in enumerate(value)
            if not is_empty(url)
        }
    if not is_empty(value):
        # Preserve legacy scalar callers without coupling it to a particular host.
        return {"extra_url": str(value).strip()}
    return {}


# Column headers of a newly created locations.xlsx, in output order.
_LOCATION_HEADERS = [
    "location",
    "bag_of_words",
    "super_region",
    "wider_region",
    "coordinate_source",
    "lat",
    "long",
    "label",
    "www.geonames.org",
    "www.wikidata.org",
]

# Workbook header -> record field, for the columns that save_locations_db fills.
_WORKBOOK_FIELDS = {
    "location": "name",
    "lat": "lat",
    "long": "long",
    "label": "label",
    "wider_region": "wider_region",
    "coordinate_source": "coordinate_source",
    "www.geonames.org": "geonames_url",
    "www.wikidata.org": "wikidata_url",
}


def _existing_rows_by_key(ws, headers):
    """Map the normalized name of each populated ``location`` cell to its row number."""
    name_column = headers.get("location")
    existing_rows = {}
    for r in range(2, ws.max_row + 1):
        name = ws.cell(r, name_column).value if name_column else None
        if name:
            existing_rows[normalize_location(name)] = r
    return existing_rows


def _column_for_header(ws, headers, header):
    """Return the column for ``header``, appending a new column headed ``header`` when it is missing."""
    column = headers.get(header)
    if column is None:
        column = ws.max_column + 1
        ws.cell(1, column).value = header
        headers[header] = column
    return column


def _fill_empty_cells(ws, headers, row_num, loc):
    """Fill the empty mapped cells of an existing row from ``loc``. Values already in the workbook are kept."""
    for header, field in _WORKBOOK_FIELDS.items():
        column = headers.get(header)
        if column is None or header == "location":
            continue
        if is_empty(ws.cell(row_num, column).value):
            new_val = loc.get(field)
            if not is_empty(new_val):
                ws.cell(row_num, column).value = new_val


def _merge_existing_row(ws, headers, row_num, loc):
    """Merge ``loc`` into the existing workbook row ``row_num``, filling only empty cells."""
    _fill_empty_cells(ws, headers, row_num, loc)
    for header, url in _extra_url_mapping(loc.get("extra_url")).items():
        column = _column_for_header(ws, headers, header)
        if is_empty(ws.cell(row_num, column).value) and not is_empty(url):
            ws.cell(row_num, column).value = url


def _append_record_row(ws, headers, loc):
    """Append a row for ``loc`` at the bottom of the workbook."""
    values = [""] * ws.max_column
    for header, field in _WORKBOOK_FIELDS.items():
        column = headers.get(header)
        if column is not None:
            values[column - 1] = loc.get(field, "") or ""
    for header, url in _extra_url_mapping(loc.get("extra_url")).items():
        column = _column_for_header(ws, headers, header)
        while len(values) < column:
            values.append("")
        values[column - 1] = url
    ws.append(values)
