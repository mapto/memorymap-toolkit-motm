"""Read workbook headers, metadati keys, and templates for the header check.

``verify_excel_headers`` and ``header_checks`` use these helpers. They define
the result types, map a file name prefix to its template, read the column
headers and metadati keys from a workbook, load every template once, and pick
the files to verify. Nothing here compares files with templates.
"""

import glob
import sys
from dataclasses import dataclass, field
from pathlib import Path

import openpyxl

# ============================================================================
# Type Definitions (Dataclasses)
# ============================================================================

# Type aliases for clarity
SheetHeaders = dict[str, list[str]]  # sheet_name -> column headers
SheetKeys = dict[str, list[str]]  # sheet_name -> keys (for metadati)


@dataclass
class VerificationError:
    """Represents a single verification discrepancy.

    A verify function appends one error per affected sheet, and one each for
    missing and extra metadati keys. ``main`` prints ``sheet`` and ``message``
    for every error. ``error_type`` is one of ``column_mismatch``,
    ``missing_keys``, ``extra_keys``, or ``missing_sheet_in_file``. ``missing``
    and ``extra`` hold column names, and ``keys`` holds metadati key names. The
    ``columns`` field is not filled in by the current checks.
    """

    error_type: str  # 'column_mismatch', 'missing_keys', 'extra_keys', etc.
    sheet: str
    message: str
    missing: list[str] = field(default_factory=list)
    extra: list[str] = field(default_factory=list)
    keys: list[str] = field(default_factory=list)
    columns: list[str] = field(default_factory=list)


@dataclass
class VersionScore:
    """Match score for a single template version."""

    score: int  # 0-100
    errors: list[VerificationError] = field(default_factory=list)


@dataclass
class VersionScores:
    """Container for scores across all template versions."""

    versions: dict[str, VersionScore] = field(default_factory=dict)


@dataclass
class FileResult:
    """Verification results for a single file.

    ``verify_files`` creates one of these per checked workbook. ``main`` reads
    ``name``, ``template``, ``has_discrepancies``, and ``errors`` to print it.
    ``sheets_checked`` counts the sheets whose names do not start with an underscore.
    ``best_matching_version`` and ``version_scores`` are meant for chronotopoi
    version matching. ``verify_files`` never sets them, so they stay None.
    """

    name: str
    prefix: str
    template: str
    has_discrepancies: bool
    sheets_checked: int
    errors: list[VerificationError] = field(default_factory=list)
    best_matching_version: str | None = None  # For chronotopoi files
    version_scores: VersionScores | None = None  # For chronotopoi files


@dataclass
class VerificationResult:
    """Complete verification results for all files.

    ``verify_files`` returns this. ``main`` checks ``error`` first, then prints
    the counters and ``files``. ``error`` is set only when the data or template
    directory is missing. In that case the counters are zero and ``files`` is
    empty.
    """

    discrepancies_found: bool
    files_checked: int
    files_with_discrepancies: int
    total_sheets_checked: int
    sheets_with_discrepancies: int
    files: list[FileResult] = field(default_factory=list)
    error: str | None = None  # Error message if verification failed


# ============================================================================
# Configuration
# ============================================================================

prefix_to_template = {
    "belege": "belege_template.xlsx",
    "chronotopoi": "chronotopoi_template_v4.xlsx",  # Consolidated to v4 only
    "metadati": "metadati_template.xlsx",
}


def get_prefix(filename: str) -> str | None:
    """Extract prefix from filename (belege_, chronotopi/chronotopoi, metadati_).

    ``verify_files`` calls this for each workbook to choose its template. The
    match is case-insensitive and looks only at the start of the name, so both
    ``chronotopi`` and ``chronotopo`` names map to ``chronotopoi``. Returns None
    for any other name, and ``verify_files`` then skips the file.

    >>> get_prefix("Belege_2020.xlsx")
    'belege'
    >>> get_prefix("chronotopo_v4.xlsx")
    'chronotopoi'
    >>> get_prefix("notes.xlsx") is None
    True
    """
    name = filename.lower()

    if name.startswith("belege_"):
        return "belege"
    elif name.startswith("chronotopi") or name.startswith("chronotopo"):
        return "chronotopoi"
    elif name.startswith("metadati_"):
        return "metadati"
    return None


def get_column_headers(wb: openpyxl.Workbook, header_row: int = 3) -> SheetHeaders:
    """Extract column headers from all sheets in workbook (row 3).

    ``load_templates`` and ``verify_files`` call this for every workbook and
    template. Sheets whose names start with an underscore are skipped as helper
    sheets. Cells with no value are dropped, so each sheet maps to a list of
    names rather than to positions. ``header_row`` is 1-based and defaults to 3,
    the row after two title rows.
    """
    headers: SheetHeaders = {}
    for sheet_name in wb.sheetnames:
        if sheet_name.startswith("_"):
            continue

        ws = wb[sheet_name]
        cols = []
        for cell in ws[header_row]:  # Third row (after 2 title rows)
            if cell.value is not None:
                cols.append(str(cell.value).strip())
        headers[sheet_name] = cols
    return headers


def get_metadati_keys(
    wb: openpyxl.Workbook, sheet_name: str | None = None
) -> SheetKeys:
    """Extract the keys in column A of a metadati sheet, from row 3 down.

    Metadati sheets list one key per row instead of using column headers. Only
    the key text is read, and the values beside it are ignored. Empty cells are
    skipped. ``load_templates`` and ``verify_metadati_file`` call this for the
    template and for each metadati workbook. A sheet name that is not in the
    workbook is skipped.

    Args:
        wb: Workbook to read.
        sheet_name: Sheet to read. Defaults to the first sheet.

    Returns:
        Mapping of sheet name to its keys, in row order.
    """
    keys: SheetKeys = {}
    sheets_to_process = [sheet_name] if sheet_name else [wb.sheetnames[0]]

    for sname in sheets_to_process:
        if sname not in wb.sheetnames:
            continue
        ws = wb[sname]
        key_list = []
        for row_num in range(3, ws.max_row + 1):
            cell = ws.cell(row=row_num, column=1)
            if cell.value is not None:
                key = str(cell.value).strip()
                if key:  # Only add non-empty keys
                    key_list.append(key)
        keys[sname] = key_list

    return keys


def normalize_metadati_keys(keys: list[str]) -> set:
    """Normalize metadati keys for comparison.

    ``verify_metadati_file`` calls this for the template keys and the file keys
    before it takes their difference. Keys are lowercased. Every key that starts
    with ``Quelle`` followed by a space becomes ``quelle *``, and every key that
    starts with ``l`` becomes ``l*``. A group counts as present when any of its
    keys is present, so a missing ``L2`` is reported only when the file has no
    ``L`` key. The same applies to the ``Quelle`` keys.

    >>> sorted(normalize_metadati_keys(["Quelle 1", "Quelle 2", "L1", "L2", "Titel"]))
    ['l*', 'quelle *', 'titel']
    """
    normalized = set()
    for key in keys:
        key_lower = key.lower()
        if key_lower.startswith("quelle "):
            # Treat all "Quelle X" as a single pattern "Quelle *"
            normalized.add("quelle *")
        elif key_lower.startswith("l"):
            # Treat all keys starting with "L" as a single pattern "L*"
            normalized.add("l*")
        else:
            normalized.add(key_lower)
    return normalized


def to_lowercase_set(items: list[str]) -> set:
    """Convert a list of strings to a lowercase set for case-insensitive comparison."""
    return set(item.lower() for item in items)


def load_workbook(path: Path) -> openpyxl.Workbook | None:
    """Load workbook from path.

    Formula cells are read as their last saved value (``data_only=True``), not as
    formula text. Any exception is printed to stderr as an error. ``load_templates``
    and ``verify_files`` call this, and they skip any file or template that comes
    back as None.
    """
    try:
        return openpyxl.load_workbook(str(path), data_only=True)
    except Exception as e:
        print(f"ERROR: Failed to load {path}: {e}", file=sys.stderr)
        return None


def load_templates(template_dir: Path) -> tuple[dict, dict[str, SheetKeys]]:
    """Load all templates from template directory.

    ``verify_files`` calls this once per run, so each template is read a single
    time. Chronotopoi uses only the consolidated v4 template. A missing template
    is reported as a warning on stderr, and an unreadable one as an error. Either
    way it is left out, so files with its prefix are skipped. The metadati keys
    come from the first sheet of the metadati template.

    Args:
        template_dir: Directory that holds the template workbooks.

    Returns:
        A tuple ``(templates, template_keys)``. ``templates`` maps each prefix to
        ``{sheet_name: [headers]}``. ``template_keys`` maps ``"metadati"`` to
        ``{first_sheet_name: [keys]}``.
    """
    templates = {}
    template_keys: dict[str, SheetKeys] = {}

    for prefix, template_file in prefix_to_template.items():
        template_path = template_dir / template_file
        if template_path.exists():
            wb = load_workbook(template_path)
            if wb:
                templates[prefix] = get_column_headers(wb)
                # For metadati, also extract keys from the first sheet
                if prefix == "metadati" and wb.sheetnames:
                    template_keys[prefix] = get_metadati_keys(wb, wb.sheetnames[0])
        else:
            print(f"WARNING: Template not found: {template_path}", file=sys.stderr)

    return templates, template_keys


def get_files_to_verify(
    data_dir: Path, file_to_check: str | list[str] | None = None
) -> list[Path]:
    """Get list of Excel files to verify.

    ``main`` passes the command-line arguments here. A single string is tried as
    a glob pattern first and then as a literal path. Several arguments arrive as a
    list, because the shell has already expanded any glob. With no argument, every
    ``*.xlsx`` file in ``data_dir`` is returned. Results are sorted, and paths
    from the command line are resolved against the current directory.

    Args:
        data_dir: Directory searched when no file is given.
        file_to_check: A glob pattern, a literal path, a list of paths, or None.

    Returns:
        Sorted list of workbook paths. Only a literal path is checked for
        existence.

    Raises:
        SystemExit: If file_to_check is a literal path that does not exist.
    """
    if file_to_check:
        if isinstance(file_to_check, list):
            # Multiple arguments passed from shell (glob expansion)
            excel_files = [Path(f).resolve() for f in sorted(file_to_check)]
        else:
            # Single file or glob pattern - try glob first, then literal path
            glob_files = glob.glob(file_to_check)
            if glob_files:
                # Glob matched files
                excel_files = [Path(f).resolve() for f in sorted(glob_files)]
            else:
                # No glob matches - treat as literal file path
                file_path = Path(file_to_check).resolve()
                if not file_path.exists():
                    print(f"ERROR: File not found: {file_path}", file=sys.stderr)
                    sys.exit(1)
                excel_files = [file_path]
    else:
        # All files mode: get all xlsx files (exclude Zone.Identifier files)
        excel_files = [
            f
            for f in data_dir.glob("*.xlsx")
            if ":zone.identifier" not in f.name.lower()
        ]
        excel_files.sort()

    return excel_files
