"""Small helpers for reading cells and describing rows in findings."""

from __future__ import annotations

from typing import Any, Mapping

from utils import clean_str

TIME_COLUMN = "date_label"
DATE_COLUMNS = ("date_start", "date_end")


def cell(row: Mapping[Any, Any], column: str) -> str:
    """Return a cleaned cell; the notebook's astype(str) turns blanks into "nan"."""
    return clean_str(row.get(column, ""))


def has_outer_spaces(raw: object) -> bool:
    text = "" if raw is None else str(raw)
    return text not in ("", "nan", "None") and text != text.strip()


def location_of(row: Mapping[Any, Any]) -> str:
    return f"{row['source_workbook']} [{row['name']}] row {row['excel_row']}"


def use_of(row: Mapping[Any, Any], column: str) -> str:
    """Return the location of one cell, as ``file [sheet] row N, column X``."""
    return f"{location_of(row)}, column {column}"
