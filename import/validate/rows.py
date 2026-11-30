"""Small helpers for reading cells and describing rows in findings."""

from __future__ import annotations

from typing import Any, Mapping, Sequence

from utils import clean_str

ROW_LIST_LIMIT = 8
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


def format_rows(numbers: Sequence[int]) -> str:
    shown = ", ".join(str(number) for number in numbers[:ROW_LIST_LIMIT])
    noun = "row" if len(numbers) == 1 else "rows"
    more = " ..." if len(numbers) > ROW_LIST_LIMIT else ""
    return f"{noun} {shown}{more}"


def summarize(counts: Mapping[str, int], limit: int = 10) -> str:
    items = [f"{value!r} ({count})" for value, count in sorted(counts.items())[:limit]]
    hidden = len(counts) - limit
    return ", ".join(items) + (f", and {hidden} more" if hidden > 0 else "")
