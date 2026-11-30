"""Parse German date expressions from the source workbooks into Timespans.

The Excel sheets and taxonomy labels record dates as free text, for example
``19. Januar 1913``, ``Januar 1934``, ``1930er Jahre``, ``194?``,
``ca. 1929–1935``, ``Ende 1942- Mai 1945``, or ``1932/Januar 1933``. A fixed
``strptime`` format cannot read these forms, and a plain ``date`` cannot hold
the end of a range or a certainty label. Each expression becomes a ``Timespan``
with a start, an end, a point flag, and a certainty label, so a year such as
``1942`` is kept as the whole year.

Parsing callers are ``events.py`` and ``validate`` (``parse_date``),
``metadati/sheets.py`` (``parse_date`` and ``parse_date_range``),
``metadati/values.py``, ``metadati/timespans.py``, ``person_biography/spans.py``,
``taxonomy/tree.py``, and ``chronotopi.ipynb`` (``parse_timespan``). The person
biography and taxonomy modules also use ``Timespan`` as a value type.

``Timespan`` lives in ``timespan_model.py`` and the single-expression helpers in
``timespan_expr.py``; this module keeps the public parsing entry points.

Run the embedded doctests with::

    python timespan.py
"""

import calendar
from datetime import date
from typing import Any

from timespan_expr import (
    _last_day,
    _normalize_raw_text,
    _parse_expression,
    _split_qualifiers,
)
from timespan_model import Timespan


def parse_timespan(raw: Any) -> Timespan:
    """Convert one raw spreadsheet value into a Timespan.

    The source workbooks hold dates as German free text. The rules for partial
    dates live in this one parser. Importers such as ``metadati/values.py`` and
    ``taxonomy/tree.py`` call it directly, and ``parse_date`` and
    ``parse_date_range`` call it too, so the importers share one reading. Blank
    input, ``-``, ``?``, and text that is not a date give an empty Timespan rather
    than None. An impossible calendar date such as ``31.02.1900`` raises
    ``ValueError``.

    Qualifiers such as ``ca.``, ``vor``, or ``nach`` and parenthesized notes are
    removed. Data is read as a range when it has an en dash, when it
    is a year range such as ``1928-1932``, ``1936-38``, or ``1938-194?``, when a
    hyphen is followed by a space or letter, or when it has a slash other than in
    DD/MM/YYYY. Text with no separator is a single expression that covers its
    full precision. Certainty is ``"estimated"`` when there is a qualifier, an
    ``Ende YYYY`` value, or any date less precise than a day. Otherwise it is
    None.

    >>> parse_timespan("19. Januar 1913")  # doctest: +NORMALIZE_WHITESPACE
    Timespan(start=datetime.date(1913, 1, 19), end=datetime.date(1913, 1, 19),
             is_point=True, certainty=None)

    >>> parse_timespan("ca. 1929–1935")  # doctest: +NORMALIZE_WHITESPACE
    Timespan(start=datetime.date(1929, 1, 1), end=datetime.date(1935, 12, 31),
             is_point=False, certainty='estimated')

    >>> parse_timespan("Ende 1942- Mai 1945")  # doctest: +NORMALIZE_WHITESPACE
    Timespan(start=datetime.date(1942, 12, 31), end=datetime.date(1945, 5, 31),
             is_point=False, certainty='estimated')

    >>> parse_timespan("1932/Januar 1933")  # doctest: +NORMALIZE_WHITESPACE
    Timespan(start=datetime.date(1932, 1, 1), end=datetime.date(1933, 1, 31),
             is_point=False, certainty='estimated')

    >>> parse_timespan("1941-08-25")  # doctest: +NORMALIZE_WHITESPACE
    Timespan(start=datetime.date(1941, 8, 25), end=datetime.date(1941, 8, 25),
             is_point=True, certainty=None)

    >>> parse_timespan("25/08/1941*")  # doctest: +NORMALIZE_WHITESPACE
    Timespan(start=datetime.date(1941, 8, 25), end=datetime.date(1941, 8, 25),
             is_point=True, certainty=None)

    >>> parse_timespan("1930er Jahre")  # doctest: +NORMALIZE_WHITESPACE
    Timespan(start=datetime.date(1930, 1, 1), end=datetime.date(1939, 12, 31),
             is_point=True, certainty='estimated')

    >>> parse_timespan("1. Weltkrieg")
    Timespan(start=None, end=None, is_point=True, certainty=None)

    >>> parse_timespan("194?")  # doctest: +NORMALIZE_WHITESPACE
    Timespan(start=datetime.date(1940, 1, 1), end=datetime.date(1949, 12, 31),
             is_point=True, certainty='estimated')

    >>> parse_timespan("Während des Dienstes")
    Timespan(start=None, end=None, is_point=True, certainty=None)

    >>> parse_timespan("")
    Timespan(start=None, end=None, is_point=True, certainty=None)

    >>> parse_timespan("-")
    Timespan(start=None, end=None, is_point=True, certainty=None)

    >>> parse_timespan("1928-1932")  # doctest: +NORMALIZE_WHITESPACE
    Timespan(start=datetime.date(1928, 1, 1), end=datetime.date(1932, 12, 31),
             is_point=False, certainty='estimated')

    >>> parse_timespan("1936-38")  # doctest: +NORMALIZE_WHITESPACE
    Timespan(start=datetime.date(1936, 1, 1), end=datetime.date(1938, 12, 31),
             is_point=False, certainty='estimated')

    >>> parse_timespan("1938-194?")  # doctest: +NORMALIZE_WHITESPACE
    Timespan(start=datetime.date(1938, 1, 1), end=datetime.date(1949, 12, 31),
             is_point=False, certainty='estimated')

    >>> parse_timespan("28.1.1890–1942")  # doctest: +NORMALIZE_WHITESPACE
    Timespan(start=datetime.date(1890, 1, 28), end=datetime.date(1942, 12, 31),
             is_point=False, certainty='estimated')

    >>> parse_timespan("22.5.1862–26.9.1942")  # doctest: +NORMALIZE_WHITESPACE
    Timespan(start=datetime.date(1862, 5, 22), end=datetime.date(1942, 9, 26),
             is_point=False, certainty=None)
    """
    if not raw:
        return Timespan()

    s = _normalize_raw_text(raw)
    if not s or s in ("-", "?"):
        return Timespan()

    # Detect qualifier-based vagueness, then read the rest as a range or a single date
    estimated, s_clean = _split_qualifiers(s)
    return _parse_expression(s_clean, estimated)


def parse_date(raw: Any) -> str | None:
    """Parse one date string and return the start of its span as ISO text.

    A single-date cell needs one ISO string, so this wraps ``parse_timespan`` and
    keeps only ``start``. ``events.py``, ``validate``, and
    ``metadati/sheets.py`` call it for such cells. For a range such as
    ``1928-1932`` the end is dropped; use ``parse_date_range`` to keep it. A bare
    year returns 1 January, and ``Ende 1942`` returns ``1942-12-31``. Returns None
    when there is no start, which includes blank and unparseable input. An
    impossible calendar date raises ``ValueError``, as in ``parse_timespan``.

    >>> parse_date("19.06.1922")
    '1922-06-19'

    >>> parse_date("28.1.1890")
    '1890-01-28'

    >>> parse_date("1942")
    '1942-01-01'

    >>> parse_date("")

    >>> parse_date("-")

    >>> parse_date("15. Juni 1921")
    '1921-06-15'
    """
    ts = parse_timespan(raw)
    if ts.start is None:
        return None
    return ts.start.isoformat()


def parse_date_range(raw: Any) -> tuple[str | None, str | None]:
    """Parse a date or date range string into ``(start_iso, end_iso)``.

    Used for the birth-date cell of the metadati sheets, which can hold a range.
    The start is the ISO start of the first expression. The end is the ISO end of
    the second, passed through ``_range_start_iso`` (see there for when an end is
    moved to the first day of its period). A single date returns ``(start, None)``
    because no second date is implied. Returns ``(None, None)`` when the input
    cannot be parsed. An impossible calendar date raises ``ValueError``.

    >>> parse_date_range("28.1.1890–1942")
    ('1890-01-28', '1942-01-01')

    >>> parse_date_range("22.5.1862–26.9.1942")
    ('1862-05-22', '1942-09-26')

    >>> parse_date_range("17.5.1896–1923")
    ('1896-05-17', '1923-01-01')

    >>> parse_date_range("19.6.1922")
    ('1922-06-19', None)

    >>> parse_date_range("1942")
    ('1942-01-01', None)

    >>> parse_date_range("")
    (None, None)

    >>> parse_date_range("-")
    (None, None)
    """
    ts = parse_timespan(raw)
    if ts.start is None and ts.end is None:
        return None, None

    start = ts.start.isoformat() if ts.start else None
    if ts.is_point:
        return start, None
    end = _range_start_iso(ts.end) if ts.end else None
    return start, end


def cell_span(date_start: Any, date_end: Any) -> Timespan | None:
    """Return the span that the ``date_start`` and ``date_end`` cells give together.

    Each cell is read with ``parse_timespan``, so its own precision is kept: a
    bare ``1936`` covers the whole year and ``Oktober 1938`` the whole month. The
    span starts where the start cell starts and ends where the end cell ends. A
    blank or unparseable cell falls back to the other one, so a lone start cell
    gives that cell's whole period. Returns None when neither cell has a date. A
    start after the end is swapped.

    >>> cell_span("1936", "")  # doctest: +NORMALIZE_WHITESPACE
    Timespan(start=datetime.date(1936, 1, 1), end=datetime.date(1936, 12, 31),
             is_point=False, certainty=None)

    >>> cell_span("1935", "1949").end
    datetime.date(1949, 12, 31)

    >>> cell_span("", "1938-12-28").start
    datetime.date(1938, 12, 28)

    >>> cell_span("", "")
    """
    first = parse_timespan(date_start) if date_start else Timespan()
    last = parse_timespan(date_end) if date_end else Timespan()
    start = first.start or last.start
    end = last.end or first.end
    if start is None or end is None:
        return None
    if start > end:
        start, end = end, start
    return Timespan(start, end, is_point=False)


def time_level(span: Timespan) -> int:
    """Return where a span belongs in the Zeitangaben taxonomy.

    ``1`` is the top level: a whole year or anything longer. ``2`` is a whole
    month or a run of whole months inside one year. ``3`` is a day or a day
    range, including any other stretch inside one year. The span needs a start
    and an end.

    >>> time_level(Timespan(date(1914, 7, 28), date(1918, 11, 11)))
    1
    >>> time_level(Timespan(date(1933, 1, 1), date(1933, 12, 31)))
    1
    >>> time_level(Timespan(date(1938, 8, 1), date(1938, 9, 30)))
    2
    >>> time_level(Timespan(date(1938, 11, 10), date(1938, 11, 10)))
    3
    >>> time_level(Timespan(date(1938, 11, 3), date(1938, 11, 5)))
    3
    """
    if span.start is None or span.end is None:
        raise ValueError("A span needs a start and an end to have a level")
    start, end = span.start, span.end
    if start.year != end.year:
        return 1
    if (start.month, start.day, end.month, end.day) == (1, 1, 12, 31):
        return 1
    if start.day == 1 and end == _last_day(end.year, end.month):
        return 2
    return 3


def _range_start_iso(d: date) -> str:
    """Convert date to ISO, collapsing 31 December and month-ends on the 29th to 31st.

    ``parse_date_range`` calls this for the end of each range. When parse_timespan
    expands "1942" to (1942-01-01, 1942-12-31), the end represents precision, not a
    true second date. For the Django DateField we want the canonical first day, so
    such an end becomes the first day of its year or month. The rule looks only at
    the date, so an explicit end such as 30.9.1942 is also collapsed, to
    1942-09-01.

    >>> _range_start_iso(date(1942, 12, 31))
    '1942-01-01'

    >>> _range_start_iso(date(1942, 9, 26))
    '1942-09-26'

    >>> _range_start_iso(date(1934, 1, 31))
    '1934-01-01'

    >>> _range_start_iso(date(1922, 6, 19))
    '1922-06-19'
    """
    # If it's Dec 31, it was a year-only parse → use Jan 1
    if d.month == 12 and d.day == 31:
        return date(d.year, 1, 1).isoformat()
    # If it's the last day of a month, it was a month-only parse → use 1st
    if d.day == calendar.monthrange(d.year, d.month)[1] and d.day > 28:
        return date(d.year, d.month, 1).isoformat()
    return d.isoformat()


if __name__ == "__main__":
    import doctest

    doctest.testmod(verbose=True)
