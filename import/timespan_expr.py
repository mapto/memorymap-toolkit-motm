"""Parse single German date expressions into ``Timespan`` values.

These helpers read one piece of a free-text date, such as a numeric date, a
named month, a decade, a range, or an ``Ende`` qualifier, and return its start
and end dates or a ``Timespan``. ``timespan.parse_timespan`` splits the raw cell
text, calls them in order, and builds the final result.
"""

import calendar
from datetime import date
from typing import Any

import regex as re

from timespan_model import MONTHS_DE, Timespan


def _last_day(year: int, month: int) -> date:
    return date(year, month, calendar.monthrange(year, month)[1])


def _is_estimated_expr(s: str) -> bool:
    """Return True when one date expression lacks day-level precision.

    ``_certainty`` uses this to mark a span as ``"estimated"``. The imprecise
    forms are a fuzzy year (``194?``), a decade (``1930er Jahre``), a bare year
    (``1923``), and a word followed by a year (``Januar 1934``). Other trailing
    ``*`` and ``?`` markers are ignored. The check reads one expression at a
    time, so a range is checked one side at a time.

    >>> _is_estimated_expr("194?")
    True
    >>> _is_estimated_expr("1930er Jahre")
    True
    >>> _is_estimated_expr("1923")
    True
    >>> _is_estimated_expr("Januar 1934")
    True
    >>> _is_estimated_expr("19. Januar 1913")
    False
    >>> _is_estimated_expr("1941-08-25")
    False
    >>> _is_estimated_expr("28.1.1890")
    False
    """
    s = s.strip()
    if re.fullmatch(r"(\d{3})\?", s):
        return True
    s = _strip_date_markers(s)
    if re.fullmatch(r"(\d{4})er\s+jahre", s, re.IGNORECASE):
        return True
    if re.fullmatch(r"(\d{4})", s):
        return True
    if re.fullmatch(r"([a-zäöü]+\.?)\s+(\d{4})", s, re.IGNORECASE):
        return True
    return False


def _parse_partial_date_range(s: str) -> tuple[date, date] | None:
    """Parse one date expression into a ``(start, end)`` pair of dates.

    ``parse_timespan`` calls this for each side of a range and for a single
    expression. ``end`` is the last day of the precision the text gives: a full
    date maps to itself, a month to its last day, and a year or decade to
    31 December of its last year. A year or decade starts on 1 January of its
    first year. ISO dates ignore whatever follows the date, such as a time.
    Returns None when no pattern matches, and raises ``ValueError`` for an
    impossible calendar date.

    >>> _parse_partial_date_range("1941-08-25")
    (datetime.date(1941, 8, 25), datetime.date(1941, 8, 25))

    >>> _parse_partial_date_range("25/08/1941")
    (datetime.date(1941, 8, 25), datetime.date(1941, 8, 25))

    >>> _parse_partial_date_range("19. Januar 1913")
    (datetime.date(1913, 1, 19), datetime.date(1913, 1, 19))

    >>> _parse_partial_date_range("Januar 1934")
    (datetime.date(1934, 1, 1), datetime.date(1934, 1, 31))

    >>> _parse_partial_date_range("Sept. 1943")
    (datetime.date(1943, 9, 1), datetime.date(1943, 9, 30))

    >>> _parse_partial_date_range("1923")
    (datetime.date(1923, 1, 1), datetime.date(1923, 12, 31))

    >>> _parse_partial_date_range("194?")
    (datetime.date(1940, 1, 1), datetime.date(1949, 12, 31))

    >>> _parse_partial_date_range("1930er Jahre")
    (datetime.date(1930, 1, 1), datetime.date(1939, 12, 31))

    >>> _parse_partial_date_range("28.1.1890")
    (datetime.date(1890, 1, 28), datetime.date(1890, 1, 28))

    >>> _parse_partial_date_range("6.6.1896")
    (datetime.date(1896, 6, 6), datetime.date(1896, 6, 6))
    """
    s = s.strip()
    fuzzy = re.fullmatch(r"(\d{3})\?", s)
    if fuzzy:
        return _decade_span(int(fuzzy.group(1) + "0"))

    s = _strip_date_markers(s)
    for parse in (_parse_numeric_date, _parse_named_month_date, _parse_year_or_decade):
        result = parse(s)
        if result is not None:
            return result
    return None


def _strip_date_markers(s: str) -> str:
    """Remove trailing ``*`` and ``?`` markers and collapse runs of whitespace.

    ``_parse_partial_date_range`` and ``_is_estimated_expr`` both normalize
    text this way before matching it against date patterns.
    """
    s = s.rstrip("*").rstrip("?").strip()
    return re.sub(r"\s+", " ", s)


def _single_day(year: int, month: int, day: int) -> tuple[date, date]:
    """Return a one-day span as a ``(start, end)`` pair with equal ends."""
    d = date(year, month, day)
    return d, d


def _decade_span(first_year: int) -> tuple[date, date]:
    """Return the ten years from 1 January of ``first_year`` to 31 December of the last."""
    return date(first_year, 1, 1), date(first_year + 9, 12, 31)


def _parse_numeric_date(s: str) -> tuple[date, date] | None:
    """Parse an ISO datetime prefix, DD/MM/YYYY, or DD.MM.YYYY as one day.

    >>> _parse_numeric_date("1941-08-25 00:00:00")
    (datetime.date(1941, 8, 25), datetime.date(1941, 8, 25))
    >>> _parse_numeric_date("Januar 1934") is None
    True
    """
    # ISO datetime: 1941-08-25 00:00:00
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})", s)
    if m:
        return _single_day(int(m.group(1)), int(m.group(2)), int(m.group(3)))

    # DD/MM/YYYY
    m = re.fullmatch(r"(\d{1,2})/(\d{1,2})/(\d{4})", s)
    if m:
        return _single_day(int(m.group(3)), int(m.group(2)), int(m.group(1)))

    # DD.MM.YYYY
    m = re.fullmatch(r"(\d{1,2})\.(\d{1,2})\.(\d{4})", s)
    if m:
        return _single_day(int(m.group(3)), int(m.group(2)), int(m.group(1)))
    return None


def _parse_named_month_date(s: str) -> tuple[date, date] | None:
    """Parse ``DD. MonthName YYYY`` as one day and ``MonthName YYYY`` as a whole month.

    Returns None when the month name is not in ``MONTHS_DE``.
    """
    # DD. MonthName YYYY
    m = re.fullmatch(r"(\d{1,2})\.?\s+([a-zäöü]+\.?)\s+(\d{4})", s, re.IGNORECASE)
    if m:
        month = MONTHS_DE.get(m.group(2).lower().rstrip("."))
        if month:
            return _single_day(int(m.group(3)), month, int(m.group(1)))

    # MonthName YYYY → full month range
    m = re.fullmatch(r"([a-zäöü]+\.?)\s+(\d{4})", s, re.IGNORECASE)
    if m:
        month = MONTHS_DE.get(m.group(1).lower().rstrip("."))
        if month:
            year = int(m.group(2))
            return date(year, month, 1), _last_day(year, month)
    return None


def _parse_year_or_decade(s: str) -> tuple[date, date] | None:
    """Parse ``1930er Jahre`` as a decade and a plain ``1923`` as a whole year."""
    # Decade: 1930er Jahre
    m = re.fullmatch(r"(\d{4})er\s+jahre", s, re.IGNORECASE)
    if m:
        return _decade_span(int(m.group(1)))

    # Plain year → full year range
    m = re.fullmatch(r"(\d{4})", s)
    if m:
        year = int(m.group(1))
        return date(year, 1, 1), date(year, 12, 31)
    return None


def _parse_ende(part: str) -> tuple[date, date] | None:
    """Map an ``Ende YYYY`` expression to 31 December of that year.

    ``_try_range`` and the single-value branch call this before
    ``_parse_partial_date_range``. ``Ende 1942`` means "at the end of 1942",
    so the point is 31 December 1942 rather than the whole year. Returns None
    for other text, so the caller can fall back to that function.
    """
    m = re.fullmatch(r"ende\s+(\d{4})", part.strip(), re.IGNORECASE)
    if m:
        d = date(int(m.group(1)), 12, 31)
        return d, d
    return None


def _certainty(estimated: bool, *parts: str) -> str | None:
    """Return ``"estimated"`` when a span is imprecise, otherwise None.

    ``estimated`` is True when ``_split_qualifiers`` removed a qualifier such as
    ``ca.``. Otherwise any part (one side of a range, or the single expression)
    that ``_is_estimated_expr`` accepts, or that starts with ``Ende YYYY``, makes
    the span estimated. So a year-only or qualified date is marked
    ``"estimated"`` rather than left as None.
    """
    if estimated:
        return "estimated"
    for p in parts:
        if _is_estimated_expr(p) or re.match(r"(?i)ende\s+\d{4}", p.strip()):
            return "estimated"
    return None


def _try_range(left: str, right: str, estimated: bool) -> Timespan:
    """Build a range from the expressions on either side of a separator.

    ``_parse_expression`` calls this for each en dash, hyphen, or slash
    separator. The start comes from the left expression and the end from the
    right one, each at its full precision. When only the left side parses,
    the span covers that side alone. When the left side does not parse, the
    result is empty even when the right side does, so that end date is
    discarded.
    """
    start_range = _parse_ende(left) or _parse_partial_date_range(left)
    end_range = _parse_ende(right) or _parse_partial_date_range(right)
    if start_range is None:
        return Timespan()
    end = end_range[1] if end_range else start_range[1]
    return Timespan(
        start_range[0],
        end,
        is_point=False,
        certainty=_certainty(estimated, left, right),
    )


def _split_qualifiers(s: str) -> tuple[bool, str]:
    """Remove leading qualifiers and parenthesized notes from one expression.

    Returns ``(estimated, cleaned)``, where ``estimated`` is True when a
    qualifier such as ``ca.``, ``vor``, or ``nach`` was removed.
    """
    qualifiers = (
        r"^(ca\.\s*|ab\s+|vor\s+|nach\s+dem\s+|nach\s+|bis\s+|während\s+des\s+\w+\s*)"
    )
    estimated = bool(re.match(qualifiers, s, re.IGNORECASE))
    s_clean = re.sub(qualifiers, "", s, flags=re.IGNORECASE).strip()

    # Strip trailing annotations like "(ca. 2 Monate)"
    s_clean = re.sub(r"\(.*?\)", "", s_clean).strip()
    return estimated, s_clean


def _normalize_raw_text(raw: Any) -> str:
    """Convert one raw spreadsheet value into the text that ``parse_timespan`` reads.

    Excel may expose integer years as floats, and some chronotopi sheets use a
    year-first dotted date format alongside the usual German day-first one.
    """
    s = str(raw).strip().strip('"').strip()

    if re.fullmatch(r"\d{4}\.0", s):
        s = s[:-2]
    year_first_dotted = re.fullmatch(r"(\d{4})\.(\d{1,2})\.(\d{1,2})", s)
    if year_first_dotted:
        year, month, day = year_first_dotted.groups()
        s = f"{year}-{int(month):02d}-{int(day):02d}"

    # A few source labels omit the space after the day dot (for example,
    # ``03.Juli 1880``); normalize that spelling before parsing German dates.
    return re.sub(r"(?<=\d)\.(?=[A-Za-zÄÖÜäöü])", ". ", s)


def _parse_year_range(s: str, estimated: bool) -> Timespan | None:
    """Parse a plain year range such as 1928-1932, 1936-38, or 1938-194?.

    Returns None when ``s`` has none of these forms.
    """
    m = re.fullmatch(r"(\d{4})-(\d{4})", s)
    if m:
        cert = _certainty(estimated, m.group(1), m.group(2))
        return Timespan(
            date(int(m.group(1)), 1, 1),
            date(int(m.group(2)), 12, 31),
            is_point=False,
            certainty=cert,
        )

    # YYYY-YY (short end year like 1936-38 → 1936-1938)
    m = re.fullmatch(r"(\d{4})-(\d{2})", s)
    if m:
        century = m.group(1)[:2]
        end_year = int(century + m.group(2))
        return Timespan(
            date(int(m.group(1)), 1, 1),
            date(end_year, 12, 31),
            is_point=False,
            certainty=_certainty(estimated, m.group(1), m.group(2)),
        )

    # YYYY-YYY? (fuzzy short end year like 1938-194? → 1938 to 1940–1949)
    m = re.fullmatch(r"(\d{4})-(\d{3})\?", s)
    if m:
        end_decade = int(m.group(2) + "0")
        return Timespan(
            date(int(m.group(1)), 1, 1),
            date(end_decade + 9, 12, 31),
            is_point=False,
            certainty="estimated",
        )
    return None


def _parse_expression(s: str, estimated: bool) -> Timespan:
    """Read one qualifier-free expression as a range or as a single date.

    Separators are tried in this order: en dash, plain year range, hyphen, and
    slash. A slash is not a separator in DD/MM/YYYY. Text with no separator is
    a single expression that covers its full precision.
    """
    # En dash — always a range separator
    m = re.search(r"\s*–\s*", s)
    if m:
        return _try_range(s[: m.start()], s[m.end() :], estimated)

    year_range = _parse_year_range(s, estimated)
    if year_range is not None:
        return year_range

    # Hyphen — separator only if followed by space or letter (protects ISO dates)
    m = re.search(r"-\s+|-(?=[A-Za-zÄÖÜäöü])", s)
    if m:
        return _try_range(s[: m.start()], s[m.end() :], estimated)

    # Slash — range separator (1932/Januar 1933), but not in DD/MM/YYYY
    if not re.fullmatch(r"\d{1,2}/\d{1,2}/\d{4}\*?", s):
        slash_sep = re.split(r"\s*/\s*", s, maxsplit=1)
        if len(slash_sep) == 2:
            return _try_range(slash_sep[0], slash_sep[1], estimated)

    # Single value — a single expression, not a range of two dates
    single = _parse_ende(s) or _parse_partial_date_range(s)
    if single:
        return Timespan(
            single[0], single[1], is_point=True, certainty=_certainty(estimated, s)
        )
    return Timespan()
