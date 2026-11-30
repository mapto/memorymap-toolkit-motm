"""Checks of the source folder: workbooks that open, headers, and stray sources."""

from __future__ import annotations

from pathlib import Path

import openpyxl

from validate import paths
from validate.report import ERROR, FILES, HEADERS, PLACES, WARNING, Report
from verify_excel_headers import verify_files


def chronotopi_workbooks() -> list[Path]:
    """Mirror cell 2: top-level chronotopi files, without hidden or marker files.

    The notebook globs ``*chronotop*`` in the source folder and drops the
    ``:Zone.Identifier`` marker files. This does the same and sorts the result.
    ``check_files`` calls it, and ``run_checks`` passes the ``.xlsx`` paths that
    ``check_files`` returns to the later checks. Non-xlsx matches are included so
    that ``check_files`` can report them.
    """
    return sorted(
        path
        for path in paths.SOURCE_DIR.glob("*chronotop*")
        if not path.name.startswith(".") and not path.name.endswith(":Zone.Identifier")
    )


def check_files(report: Report) -> list[Path]:
    """Check the source folder for unreadable workbooks and non-.xlsx chronotopi files.

    The notebook opens every chronotopi file with openpyxl and stops at the first
    one that fails, so this check reports each bad file before the run. Every
    ``*.xlsx`` in the source folder is also opened read-only, because the metadata
    and belege imports read workbooks from the same folder. Returns the chronotopi
    ``.xlsx`` paths in sorted order for the checks that read them.
    """
    for path in chronotopi_workbooks():
        if path.suffix != ".xlsx":
            report.add(
                ERROR,
                FILES,
                "FILE-NOT-XLSX",
                "chronotopi file is not an .xlsx workbook; the notebook cannot read it",
                value=path.name,
                where=paths.display(path),
            )
    for path in sorted(paths.SOURCE_DIR.glob("*.xlsx")):
        try:
            openpyxl.load_workbook(path, read_only=True).close()
        except Exception as exc:
            report.add(
                ERROR,
                FILES,
                "FILE-UNREADABLE",
                f"cannot be opened as a workbook ({exc})",
                value=path.name,
                where=paths.display(path),
            )
    return [path for path in chronotopi_workbooks() if path.suffix == ".xlsx"]


def check_headers(report: Report) -> None:
    """Compare every source workbook header with its template (verify_excel_headers).

    ``verify_files`` checks each ``*.xlsx`` in the source folder against its
    template. A missing column is an ERROR, because the import reads columns by
    name. An extra column is a WARNING. If the verifier itself fails, for example
    because a folder is missing, that failure is reported as one ERROR.
    """
    result = verify_files(paths.SOURCE_DIR, paths.TEMPLATE_DIR)
    if result.error:
        report.add(
            ERROR,
            HEADERS,
            "HEADER-VERIFY-FAILED",
            f"header verification failed: {result.error}",
        )
        return
    for file_result in result.files:
        for error in file_result.errors:
            details = []
            if error.missing:
                details.append(f"missing: {', '.join(error.missing)}")
            if error.extra:
                details.append(f"extra: {', '.join(error.extra)}")
            suffix = f" ({'; '.join(details)})" if details else ""
            report.add(
                ERROR if error.missing else WARNING,
                HEADERS,
                "HEADER-MISSING-COLUMN" if error.missing else "HEADER-MISMATCH",
                f"{error.message}{suffix}",
                value=", ".join(error.missing or error.extra or error.keys),
                where=f"{file_result.name} [{error.sheet}]",
                hint=f"compare with the template in {paths.TEMPLATE_DIR.name}",
            )


def check_rebuild_scope(report: Report) -> None:
    """Flag location-rebuild sources under data/ that lie outside the source folder.

    ``rebuild_locations`` searches all of data/ recursively for chronotopi and
    metadata workbooks, but the notebook reads only the source folder. A file
    found elsewhere can change the location workbook without any other check
    seeing it, so each one is reported as a WARNING.
    """
    for pattern in ("*chronotop*.xlsx", "metadati*.xlsx"):
        for path in sorted(paths.DATA_DIR.rglob(pattern)):
            if path.parent != paths.SOURCE_DIR:
                report.add(
                    WARNING,
                    PLACES,
                    "REBUILD-OUTSIDE-SOURCE",
                    "the location rebuild reads this workbook as a source, "
                    f"but it is outside {paths.display(paths.SOURCE_DIR)}",
                    value=path.name,
                    where=paths.display(path),
                )
