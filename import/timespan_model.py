"""Define the ``Timespan`` value type and the German month names.

``timespan`` re-exports these names, so callers keep importing them from there.
This module holds only data: the immutable ``Timespan`` and the lookup tables
that the date parser and the taxonomy import share.
"""

from dataclasses import dataclass
from datetime import date


@dataclass(frozen=True)
class Timespan:
    """Represent an immutable time span with optional start and end dates.

    Source dates are often partial, such as a bare year, a decade, or a month.
    A Timespan keeps the known start and end together with a point flag and a
    certainty label, so a year is stored as the whole year rather than as one
    day. It is frozen, so a span is hashable and callers cannot change it.

    Attributes:
        start: The start date (or the only known date).
        end: The end date. Defaults to start when the constructor omits it.
        is_point: True for a single date or a single expression. The constructor
                  sets it to whether start and end coincide when it is omitted.
                  ``parse_timespan`` sets it True for every single expression, so
                  ``1923`` has ``is_point`` True and an end on 31 December.
        certainty: Optional string indicating confidence level.
                   Values: ``"estimated"`` (set by ``parse_timespan``),
                   ``"certain"``, ``"probable"``, ``"uncertain"``, and
                   ``"disputed"`` (the vocabulary of the source
                   ``date_certainty`` column), or ``None`` (not set).

    >>> Timespan()
    Timespan(start=None, end=None, is_point=True, certainty=None)

    >>> Timespan(date(1922, 6, 19))  # doctest: +NORMALIZE_WHITESPACE
    Timespan(start=datetime.date(1922, 6, 19), end=datetime.date(1922, 6, 19),
             is_point=True, certainty=None)

    >>> Timespan(date(1922, 6, 19), date(1945, 5, 8))  # doctest: +NORMALIZE_WHITESPACE
    Timespan(start=datetime.date(1922, 6, 19), end=datetime.date(1945, 5, 8),
             is_point=False, certainty=None)

    >>> Timespan(date(1922, 6, 19),
    ...          certainty="probable")  # doctest: +NORMALIZE_WHITESPACE
    Timespan(start=datetime.date(1922, 6, 19), end=datetime.date(1922, 6, 19),
             is_point=True, certainty='probable')
    """

    start: date | None = None
    end: date | None = None
    is_point: bool = True
    certainty: str | None = None

    def __init__(
        self,
        start: date | None = None,
        end: date | None = None,
        *,
        is_point: bool | None = None,
        certainty: str | None = None,
    ):
        """Create a span, filling in the end date and point flag when omitted.

        ``end`` defaults to ``start``, so one date gives a point span. ``is_point``
        defaults to whether start and end coincide, so two different dates give a
        range without the caller saying so. The generated dataclass ``__init__``
        would leave ``end`` as None and mark every span as a point, which is why
        this explicit method is defined. ``is_point`` and ``certainty`` are
        keyword-only. The fields are set with ``object.__setattr__`` because the
        class is frozen.
        """
        object.__setattr__(self, "start", start)
        object.__setattr__(self, "end", end if end is not None else start)
        if is_point is None:
            object.__setattr__(self, "is_point", start == self.end)
        else:
            object.__setattr__(self, "is_point", is_point)
        object.__setattr__(self, "certainty", certainty)

    def as_tuple(self) -> tuple[date | None, date | None]:
        return (self.start, self.end)


MONTHS_DE = {
    "januar": 1,
    "februar": 2,
    "märz": 3,
    "april": 4,
    "mai": 5,
    "juni": 6,
    "juli": 7,
    "august": 8,
    "september": 9,
    "oktober": 10,
    "november": 11,
    "dezember": 12,
    "jan": 1,
    "feb": 2,
    "mär": 3,
    "apr": 4,
    "jun": 6,
    "jul": 7,
    "aug": 8,
    "sep": 9,
    "sept": 9,
    "okt": 10,
    "nov": 11,
    "dez": 12,
}


MONTH_NAMES_DE = (
    "Januar",
    "Februar",
    "März",
    "April",
    "Mai",
    "Juni",
    "Juli",
    "August",
    "September",
    "Oktober",
    "November",
    "Dezember",
)
