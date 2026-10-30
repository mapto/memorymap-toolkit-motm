#!/usr/bin/env python3
r"""Check the column headers and metadati keys of the source workbooks.

Workbooks in ``data/nuove schede`` with a known prefix are compared with the
template for that prefix in ``data/template``. The prefixes are ``belege_``,
``chronotopi`` or ``chronotopo``, and ``metadati_``. Imports read cells by
column name, so a renamed or missing column can pass silently.
``validate_data.py`` calls ``verify_files`` from its read-only report.

Usage::

    verify_excel_headers.py                # all files in data/nuove schede
    verify_excel_headers.py <filepath>     # one file, relative to the CWD
    verify_excel_headers.py <glob_pattern> # files matching a glob pattern

Examples::

    uv run verify_excel_headers.py
    uv run verify_excel_headers.py metadati_file.xlsx
    uv run verify_excel_headers.py metadati_*.xlsx

``DATA_DIR`` and ``TEMPLATE_DIR`` override the default folders. The exit code is
0 when no discrepancies are found, 1 when some are found or the run fails, and
130 when the user interrupts it.
"""

import glob
import os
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


def get_files_to_verify(data_dir: Path, file_to_check=None) -> list[Path]:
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


def verify_metadati_file(
    wb: openpyxl.Workbook,
    file_headers: SheetHeaders,
    template_headers: SheetHeaders,
    template_keys_dict: SheetKeys,
) -> list[VerificationError]:
    """Verify a metadati file structure.

    The first sheet lists keys in column A. Those keys are compared with the
    template keys, which are looked up under the file's first sheet name. Each
    later sheet whose name does not start with an underscore is compared by its
    column headers. Sheets that exist only in the file or only in the template
    are not reported here. ``verify_files`` calls this for each metadati workbook
    once its template has loaded.

    Args:
        wb: Workbook to verify.
        file_headers: Column headers of each sheet, from ``get_column_headers``.
        template_headers: Column headers of each template sheet.
        template_keys_dict: Template keys keyed by sheet name, from
            ``load_templates``.

    Returns:
        One error for missing keys, one for extra keys, and one per sheet with
        column differences. The list is empty when the file conforms.
    """
    errors: list[VerificationError] = []

    if not wb.sheetnames:
        return errors

    first_sheet = wb.sheetnames[0]

    # Check first sheet (key-value format)
    file_keys = get_metadati_keys(wb, first_sheet)[first_sheet]

    # Normalize keys for comparison
    file_keys_normalized = normalize_metadati_keys(file_keys)
    template_keys_normalized = normalize_metadati_keys(
        template_keys_dict.get(first_sheet, [])
    )

    missing_keys = template_keys_normalized - file_keys_normalized
    extra_keys = file_keys_normalized - template_keys_normalized

    if missing_keys:
        errors.append(
            VerificationError(
                error_type="missing_keys",
                sheet=first_sheet,
                keys=sorted(missing_keys),
                message=f"Missing {len(missing_keys)} key(s): {', '.join(sorted(missing_keys))}",
            )
        )

    if extra_keys:
        errors.append(
            VerificationError(
                error_type="extra_keys",
                sheet=first_sheet,
                keys=sorted(extra_keys),
                message=f"Extra {len(extra_keys)} key(s): {', '.join(sorted(extra_keys))}",
            )
        )

    # Check other sheets as column headers
    for sheet_name in wb.sheetnames[1:]:
        if sheet_name.startswith("_"):
            continue

        if sheet_name not in template_headers or sheet_name not in file_headers:
            continue

        template_cols = to_lowercase_set(template_headers[sheet_name])
        file_cols = to_lowercase_set(file_headers[sheet_name])

        missing = template_cols - file_cols
        extra = file_cols - template_cols

        if missing or extra:
            msg_parts = []
            if missing:
                msg_parts.append(
                    f"Missing {len(missing)} column(s): {', '.join(sorted(missing))}"
                )
            if extra:
                msg_parts.append(
                    f"Added {len(extra)} column(s): {', '.join(sorted(extra))}"
                )

            errors.append(
                VerificationError(
                    error_type="column_mismatch",
                    sheet=sheet_name,
                    missing=sorted(missing) if missing else [],
                    extra=sorted(extra) if extra else [],
                    message=" | ".join(msg_parts),
                )
            )

    return errors


def calculate_template_match_score(
    file_headers: SheetHeaders, template_headers: SheetHeaders
) -> VersionScore:
    """Calculate how well a file matches a template version.

    The score is the percentage of template columns that the file has, from 0 to
    100. A template with no columns scores 100. Missing sheets, column
    differences, and extra sheets each add a ``VerificationError``. Nothing in
    this module calls this function, so ``verify_files`` does not use the score.

    Args:
        file_headers: Column headers of the file, keyed by sheet name.
        template_headers: Column headers of one template version, keyed by sheet
            name.

    Returns:
        A ``VersionScore`` with the ``score`` percentage and the ``errors`` list.
    """
    errors: list[VerificationError] = []
    total_columns = 0
    matched_columns = 0

    # Check each sheet in template against corresponding file sheet
    for sheet_name, template_cols_list in template_headers.items():
        if sheet_name.startswith("_"):
            continue

        template_cols = to_lowercase_set(template_cols_list)
        total_columns += len(template_cols)

        if sheet_name not in file_headers:
            # Sheet in template but not in file
            errors.append(
                VerificationError(
                    error_type="missing_sheet",
                    sheet=sheet_name,
                    message=f"Sheet '{sheet_name}' from template not found in file",
                )
            )
            continue

        file_cols = to_lowercase_set(file_headers[sheet_name])
        missing = template_cols - file_cols
        extra = file_cols - template_cols

        # Count matched columns for this sheet
        matched_columns += len(template_cols - missing)

        if missing or extra:
            msg_parts = []
            if missing:
                msg_parts.append(
                    f"Missing {len(missing)} column(s): {', '.join(sorted(missing))}"
                )
            if extra:
                msg_parts.append(
                    f"Added {len(extra)} column(s): {', '.join(sorted(extra))}"
                )

            errors.append(
                VerificationError(
                    error_type="column_mismatch",
                    sheet=sheet_name,
                    missing=sorted(missing) if missing else [],
                    extra=sorted(extra) if extra else [],
                    message=" | ".join(msg_parts),
                )
            )

    # Check for extra sheets in file (not in template)
    for sheet_name in file_headers:
        if sheet_name.startswith("_"):
            continue
        if sheet_name not in template_headers:
            errors.append(
                VerificationError(
                    error_type="extra_sheet",
                    sheet=sheet_name,
                    message=f"Sheet '{sheet_name}' in file not found in template",
                )
            )

    # Calculate overall score based on matched columns
    overall_score = (
        100 if total_columns == 0 else int((matched_columns / total_columns) * 100)
    )

    return VersionScore(score=overall_score, errors=errors)


def verify_chronotopoi_file(
    file_headers: SheetHeaders, template_headers: SheetHeaders
) -> list[VerificationError]:
    """
    Verify a chronotopoi file structure against the template (v4).

    Chronotopoi files may have different sheet names but all sheets must conform
    to the same column structure. Uses the first template sheet whose name does
    not start with an underscore as the reference.

    Args:
        file_headers: Column headers extracted from file sheets
        template_headers: Column headers from template

    Returns:
        List of VerificationError objects describing discrepancies
    """
    errors: list[VerificationError] = []

    # Get reference columns from first non-hidden template sheet
    reference_cols = None
    for sheet_name, columns in template_headers.items():
        if not sheet_name.startswith("_"):
            reference_cols = to_lowercase_set(columns)
            break

    if reference_cols is None:
        # No valid template sheet found
        return errors

    # Check each non-hidden sheet in file against reference columns
    for sheet_name, headers in file_headers.items():
        if sheet_name.startswith("_"):
            continue

        file_cols = to_lowercase_set(headers)
        missing = reference_cols - file_cols
        extra = file_cols - reference_cols

        if missing or extra:
            msg_parts = []
            if missing:
                msg_parts.append(
                    f"Missing {len(missing)} column(s): {', '.join(sorted(missing))}"
                )
            if extra:
                msg_parts.append(
                    f"Added {len(extra)} column(s): {', '.join(sorted(extra))}"
                )

            errors.append(
                VerificationError(
                    error_type="column_mismatch",
                    sheet=sheet_name,
                    missing=sorted(missing) if missing else [],
                    extra=sorted(extra) if extra else [],
                    message=" | ".join(msg_parts),
                )
            )

    return errors


def verify_other_prefix_file(
    file_headers: SheetHeaders, template_headers: SheetHeaders
) -> list[VerificationError]:
    """Verify a file with prefix like 'belege' (non-metadati, non-chronotopoi).

    ``verify_files`` calls this for every known prefix other than metadati and
    chronotopoi. Each file sheet whose name does not start with an underscore is
    compared with the template sheet of the same name, and column names are
    compared case-insensitively. A file sheet with no template sheet of that name
    is skipped. A template sheet that the file lacks is reported as
    ``missing_sheet_in_file``.
    """
    errors: list[VerificationError] = []

    # Check each sheet in the file
    for sheet_name, headers in file_headers.items():
        if sheet_name.startswith("_"):
            continue

        if sheet_name not in template_headers:
            continue

        template_cols = to_lowercase_set(template_headers[sheet_name])
        file_cols = to_lowercase_set(headers)

        missing = template_cols - file_cols
        extra = file_cols - template_cols

        if missing or extra:
            msg_parts = []
            if missing:
                msg_parts.append(
                    f"Missing {len(missing)} column(s): {', '.join(sorted(missing))}"
                )
            if extra:
                msg_parts.append(
                    f"Added {len(extra)} column(s): {', '.join(sorted(extra))}"
                )

            errors.append(
                VerificationError(
                    error_type="column_mismatch",
                    sheet=sheet_name,
                    missing=sorted(missing) if missing else [],
                    extra=sorted(extra) if extra else [],
                    message=" | ".join(msg_parts),
                )
            )

    # Check for sheets in template but not in file
    for sheet_name in template_headers:
        if sheet_name.startswith("_"):
            continue
        if sheet_name not in file_headers:
            errors.append(
                VerificationError(
                    error_type="missing_sheet_in_file",
                    sheet=sheet_name,
                    message=f"Sheet '{sheet_name}' from template not found in file",
                )
            )

    return errors


def verify_files(
    data_dir: Path, template_dir: Path, file_to_check=None
) -> VerificationResult:
    """Verify Excel files in data_dir against templates in template_dir.

    ``main`` and ``validate_data.py`` both call this. It loads the templates once,
    selects the workbooks with ``get_files_to_verify``, and runs the check for
    each file: ``verify_metadati_file`` for metadati, ``verify_chronotopoi_file``
    for chronotopoi, and ``verify_other_prefix_file`` for the rest. Files without
    a known prefix or template are skipped and not counted. A workbook that cannot
    be loaded is still counted in ``files_checked``. It writes no files. Load
    problems go to stderr. A missing ``data_dir`` or ``template_dir`` is returned
    as ``error`` rather than raised, but a missing literal file path ends the
    process through ``get_files_to_verify``.

    Args:
        data_dir: Directory that holds the workbooks to check.
        template_dir: Directory that holds the template workbooks.
        file_to_check: A glob pattern, a literal path, a list of paths, or None
            to check every ``*.xlsx`` file in ``data_dir``.

    Returns:
        Counts and per-file results. ``discrepancies_found`` is True when any
        file has one or more discrepancies.
    """

    # Check directories exist
    if not data_dir.exists():
        return VerificationResult(
            discrepancies_found=False,
            files_checked=0,
            files_with_discrepancies=0,
            total_sheets_checked=0,
            sheets_with_discrepancies=0,
            error=f"Data directory not found: {data_dir}",
        )
    if not template_dir.exists():
        return VerificationResult(
            discrepancies_found=False,
            files_checked=0,
            files_with_discrepancies=0,
            total_sheets_checked=0,
            sheets_with_discrepancies=0,
            error=f"Template directory not found: {template_dir}",
        )

    # Load templates and get files to verify
    templates, template_keys = load_templates(template_dir)
    excel_files = get_files_to_verify(data_dir, file_to_check)

    # Initialize counters and results
    discrepancies_found = False
    files_checked = 0
    files_with_discrepancies = 0
    total_sheets_checked = 0
    sheets_with_discrepancies = 0
    file_results = []

    # Process each file
    for file_path in excel_files:
        prefix = get_prefix(file_path.name)

        if prefix is None:
            continue  # Skip files without recognized prefix

        if prefix not in templates:
            continue  # Skip files without templates

        files_checked += 1
        wb = load_workbook(file_path)
        if not wb:
            continue

        # Extract file headers and select appropriate verification method
        file_headers = get_column_headers(wb)
        template_headers = templates[prefix]

        # Verify based on file type
        if prefix == "metadati" and wb.sheetnames and prefix in template_keys:
            sheet_errors = verify_metadati_file(
                wb, file_headers, template_headers, template_keys[prefix]
            )
        elif prefix == "chronotopoi":
            sheet_errors = verify_chronotopoi_file(file_headers, template_headers)
        else:
            sheet_errors = verify_other_prefix_file(file_headers, template_headers)

        # Track discrepancies
        has_discrepancies = len(sheet_errors) > 0
        if has_discrepancies:
            discrepancies_found = True
            files_with_discrepancies += 1
            sheets_with_discrepancies += len(sheet_errors)

        # Count total sheets in this file (excluding hidden ones)
        sheets_in_file = sum(1 for sheet in wb.sheetnames if not sheet.startswith("_"))
        total_sheets_checked += sheets_in_file

        # Build template info
        template_info = prefix_to_template[prefix]

        # Collect file result
        file_result = FileResult(
            name=file_path.name,
            prefix=prefix,
            template=template_info,
            has_discrepancies=has_discrepancies,
            sheets_checked=sheets_in_file,
            errors=sheet_errors,
        )

        file_results.append(file_result)

    return VerificationResult(
        discrepancies_found=discrepancies_found,
        files_checked=files_checked,
        files_with_discrepancies=files_with_discrepancies,
        total_sheets_checked=total_sheets_checked,
        sheets_with_discrepancies=sheets_with_discrepancies,
        files=file_results,
    )


def _requested_files() -> str | list[str] | None:
    """Return the file argument for ``get_files_to_verify`` from the command line.

    No argument gives None. One argument is returned as a string, which may be a
    glob or a literal path. Several arguments are returned as a list, because the
    shell has already expanded any glob.
    """
    args = sys.argv[1:]
    if not args:
        return None
    if len(args) == 1:
        return args[0]
    return args


def _folders() -> tuple[Path, Path]:
    """Return the data and template folders, unless ``DATA_DIR`` or ``TEMPLATE_DIR`` is set."""
    # Use workspace relative paths
    workspace_root = Path(__file__).parent
    data_dir = workspace_root.parent / "data" / "nuove schede"
    template_dir = workspace_root.parent / "data" / "template"

    # Allow override via environment variables
    if "DATA_DIR" in os.environ:
        data_dir = Path(os.environ["DATA_DIR"])
    if "TEMPLATE_DIR" in os.environ:
        template_dir = Path(os.environ["TEMPLATE_DIR"])
    return data_dir, template_dir


def _print_file(file_info: FileResult) -> None:
    """Print the status, template, score, and errors of one checked file."""
    if file_info.has_discrepancies:
        print(f"❌ DISCREPANCIES: {file_info.name}")
    else:
        print(f"✓ OK: {file_info.name}")

    print(f"   Template: {file_info.template}")

    # Show chronotopoi version matching details
    best = file_info.best_matching_version
    if best:
        scores = file_info.version_scores
        if scores and best in scores.versions:
            print(f"   Score: {scores.versions[best].score}%")

    for error in file_info.errors:
        print(f"   [{error.sheet}] {error.message}")

    print()


def _print_summary(results: VerificationResult) -> None:
    """Print the summary block; the ratios are shown only when files were checked."""
    print("=" * 80)
    print("SUMMARY")
    print("=" * 80)
    print(f"Files checked: {results.files_checked}")
    if results.files_checked > 0:
        print(
            f"Files with discrepancies: {results.files_with_discrepancies} "
            f"out of {results.files_checked}"
        )
        print(f"Total sheets checked: {results.total_sheets_checked}")
        print(
            f"Sheets with discrepancies: {results.sheets_with_discrepancies} "
            f"out of {results.total_sheets_checked}"
        )
    print(f"Discrepancies found: {'YES' if results.discrepancies_found else 'NO'}")
    print()


def main():
    """Run the check from the command line and print the report.

    The arguments after the script name are passed to ``get_files_to_verify``.
    The default folders are ``data/nuove schede`` and ``data/template`` under the
    repository root, unless ``DATA_DIR`` or ``TEMPLATE_DIR`` is set. The report
    lists each file as OK or DISCREPANCIES with its errors, then a summary. The
    process exits with 0 when nothing is found, 1 when there are discrepancies or
    the run fails, and 130 on Ctrl-C.
    """
    file_to_check = _requested_files()
    data_dir, template_dir = _folders()

    try:
        # Run verification
        results = verify_files(data_dir, template_dir, file_to_check)

        # Handle errors
        if results.error:
            print(f"ERROR: {results.error}", file=sys.stderr)
            sys.exit(1)

        # Print report header
        print("=" * 80)
        print("EXCEL COLUMN HEADER VERIFICATION REPORT")
        print("=" * 80)
        print()

        # Print results for each file
        for file_info in results.files:
            _print_file(file_info)

        _print_summary(results)

        # Exit with appropriate code
        sys.exit(1 if results.discrepancies_found else 0)

    except KeyboardInterrupt:
        print("\nInterrupted by user", file=sys.stderr)
        sys.exit(130)
    except Exception as e:
        print(f"ERROR: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
