"""Compare one workbook with its template and report the differences.

Each ``verify_*`` function checks one file against the template for its name
prefix and returns a ``FileResult``. The metadati check compares keys as well
as column headers, and picks the closest template version by score.
``verify_excel_headers.verify_files`` calls them for every selected file.
"""

import openpyxl

from header_readers import (
    SheetHeaders,
    SheetKeys,
    VerificationError,
    VersionScore,
    get_metadati_keys,
    normalize_metadati_keys,
    to_lowercase_set,
)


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
