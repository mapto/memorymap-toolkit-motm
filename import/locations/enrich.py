"""Compute region tokens and super-region links for the locations workbook.

Each location name becomes a bag of lowercase words. A location is contained by
another when the other's words form a strict subset of its own: the name
``Gießen, Hessen`` contains every word of ``Hessen``, so ``Hessen`` is its
super-region. Use this when a workbook lacks the ``bag_of_words`` or
``super_region`` columns, or leaves ``super_region`` empty. The rebuild in
``rebuild_locations`` derives ``super_region`` from the GO taxonomy path
instead, and ``link_locations_to_regions`` in ``db`` reads the column.

Nothing here makes network calls. ``enrich_locations_xlsx`` rewrites the
workbook in place. It is exported from the package, and no script in
``import/`` calls it at present.
"""

import regex as re

# --- Bag-of-words & super-region logic ---


def tokenize_location(name):
    """Tokenize a location name into lowercase words, without punctuation.

    The set is the source of the ``bag_of_words`` column that the rebuild and
    ``enrich_locations_xlsx`` write. Punctuation is deleted rather than replaced,
    so a hyphenated name becomes one word: ``Frankfurt-Main`` yields
    ``frankfurtmain``, while ``normalize_location`` splits it into two words.
    Blank or punctuation-only names yield an empty set.
    """
    name = str(name).strip().lower()
    name = re.sub(r"[^\w\s]", "", name)
    return set(name.split()) - {""}


def compute_super_regions(locations):
    """Return ``{name: super_region_name}`` for a ``{name: bag_of_words}`` dict.

    A location A is the super-region of B when A's bag is a strict subset of B's
    bag. Among all such subsets, the one with the most words is the closest
    ancestor and is chosen. Names with no container map to an empty string.
    Names whose bag is empty are skipped and do not appear in the result.

    >>> regions = {"Hessen": {"hessen"}, "Marburg, Hessen": {"marburg", "hessen"}}
    >>> compute_super_regions(regions)
    {'Hessen': '', 'Marburg, Hessen': 'Hessen'}
    """
    items = [(name, bow) for name, bow in locations.items() if bow]
    result = {}
    for name, bow in items:
        best_parent = None
        best_len = 0
        for other_name, other_bow in items:
            if other_name == name:
                continue
            if other_bow < bow and len(other_bow) > best_len:
                best_parent = other_name
                best_len = len(other_bow)
        result[name] = best_parent or ""
    return result


def _find_column(ws, header):
    """Return the 1-indexed column whose row-1 cell equals ``header``, or None when there is none."""
    values = [ws.cell(1, c).value for c in range(1, ws.max_column + 1)]
    return values.index(header) + 1 if header in values else None


def _insert_header_column(ws, column, header):
    """Insert a blank column at ``column`` and write ``header`` into its first row."""
    ws.insert_cols(column)
    ws.cell(1, column).value = header  # type: ignore[reportAttributeAccessIssue]


def _write_bag_of_words(ws, bow_col):
    """Write each named row's bag of words into ``bow_col``.

    Returns ``{row: (name, bow)}`` for the rows that have a name in column 1.
    """
    loc_bows = {}  # row -> (name, bow_set)
    for r in range(2, ws.max_row + 1):
        name = ws.cell(r, 1).value
        if not name:
            continue
        bow = tokenize_location(name)
        ws.cell(r, bow_col).value = " ".join(sorted(bow))  # type: ignore[reportAttributeAccessIssue]
        loc_bows[r] = (str(name).strip(), bow)
    return loc_bows


def _fill_super_regions(ws, loc_bows, sr_col):
    """Fill empty ``sr_col`` cells with the super-region of each row. Non-blank cells are kept."""
    name_to_bow = {name: bow for _, (name, bow) in loc_bows.items()}
    super_regions = compute_super_regions(name_to_bow)
    for r, (name, _) in loc_bows.items():
        existing = ws.cell(r, sr_col).value
        if not existing or str(existing).strip() in ("", "nan"):
            sr = super_regions.get(name, "")
            if sr:
                ws.cell(r, sr_col).value = sr


def enrich_locations_xlsx(xlsx_path):
    """Add bag_of_words and super_region columns to an existing locations.xlsx.

    A missing ``bag_of_words`` column is inserted as column 2, and a missing
    ``super_region`` column goes right after it. Every row with a name gets a
    newly computed ``bag_of_words`` value, which replaces the value already in
    that cell. ``super_region`` is filled from ``compute_super_regions`` only
    where the cell is empty, so existing values are kept. Names are read from
    column 1, and the file is saved in place. A missing file raises
    ``FileNotFoundError``.
    """
    import openpyxl as _xl

    wb = _xl.load_workbook(xlsx_path)
    ws = wb.active
    assert ws is not None

    bow_col = _find_column(ws, "bag_of_words")
    sr_col = _find_column(ws, "super_region")
    if bow_col is None:
        bow_col = 2  # insert after column 1
        _insert_header_column(ws, bow_col, "bag_of_words")
        # Shift sr_col if it existed
        if sr_col is not None:
            sr_col += 1
    if sr_col is None:
        sr_col = bow_col + 1
        _insert_header_column(ws, sr_col, "super_region")

    loc_bows = _write_bag_of_words(ws, bow_col)
    _fill_super_regions(ws, loc_bows, sr_col)
    wb.save(xlsx_path)
