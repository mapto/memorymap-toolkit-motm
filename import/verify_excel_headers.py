#!/usr/bin/env python3
r"""Check the column headers and metadati keys of the source workbooks.

Workbooks in ``data/nuove schede`` with a known prefix are compared with the
template for that prefix in ``data/template``. The prefixes are ``belege_``,
``chronotopi`` or ``chronotopo``, and ``metadati_``. Imports read cells by
column name, so a renamed or missing column can pass silently.
``validate`` calls ``verify_files`` from its read-only report. Workbook readers
live in ``header_readers.py`` and the per-file comparisons in
``header_checks.py``.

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

import os
import sys
from pathlib import Path

from header_checks import (
    verify_chronotopoi_file,
    verify_metadati_file,
    verify_other_prefix_file,
)
from header_readers import (
    FileResult,
    VerificationResult,
    get_column_headers,
    get_files_to_verify,
    get_prefix,
    load_templates,
    load_workbook,
    prefix_to_template,
)


def verify_files(
    data_dir: Path,
    template_dir: Path,
    file_to_check: str | list[str] | None = None,
) -> VerificationResult:
    """Verify Excel files in data_dir against templates in template_dir.

    ``main`` and ``validate`` both call this. It loads the templates once,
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


def main() -> None:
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
