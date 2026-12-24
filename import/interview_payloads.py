"""Normalize interview values and build Interview payloads for the API.

The metadata and Belege importers share these helpers, so both build the same
payload shape. ``api_client.upsert_interviews`` merges the payloads by archive
ID and sends them. Nothing here makes a request.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from models import Interview
from utils import clean_str, is_empty


def normalize_interview_id(value: object) -> str | None:
    """Return the archive-ID format used by the Interview table.

    Source files sometimes omit zero-padding, so ``IS_E_170`` becomes
    ``IS_E_00170``. Normalizing here means metadata and citation imports use the
    same lookup key. Blank input returns ``None``. Values that are not an
    uppercase prefix, one letter, and digits are returned trimmed but unchanged.
    """
    archive_id = clean_str(value)
    if not archive_id:
        return None
    match = re.fullmatch(r"([A-Z]+_[A-Z])_(\d+)", archive_id)
    if not match:
        return archive_id
    return f"{match.group(1)}_{match.group(2).zfill(5)}"


def normalize_interview_date(value: object) -> str | None:
    """Convert supported spreadsheet date values to an ISO date string.

    ``datetime`` and ``date`` objects are converted directly. Text is accepted as
    ``dd.mm.yyyy`` or ``yyyy-mm-dd``. Blank cells and anything else return
    ``None``. A year-only source value is intentionally ignored because the
    database field is a full ``DateField`` and a fabricated month/day would
    mislead.
    """
    if is_empty(value):
        return None
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    raw_value = clean_str(value)
    for date_format in ("%d.%m.%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(raw_value, date_format).date().isoformat()
        except ValueError:
            continue
    return None


def normalize_interview_type(value: object) -> str:
    """Normalize the metadata workbook's interview-type label.

    The workbook writes labels such as ``Interview (oral)``. The ``Interview``
    prefix and the surrounding brackets are removed, leaving ``oral``. Blank
    cells and cells that start with ``#`` return an empty string.
    """
    interview_type = clean_str(value)
    if not interview_type or interview_type.startswith("#"):
        return ""
    interview_type = re.sub(r"^Interview\s*", "", interview_type, flags=re.IGNORECASE)
    return interview_type.strip("()")


@dataclass(frozen=True)
class InterviewDetails:
    """Optional metadata for one Interview payload.

    Passed as ``details`` to ``build_interview_payload``. A field left at its default
    is omitted from the payload.
    """

    interview_type: str | None = None
    interview_date: Any = None
    place: str | None = None
    urls: Sequence[int] | None = None

    @classmethod
    def from_interview(
        cls, interview: Interview, *, urls: Sequence[int] | None = None
    ) -> InterviewDetails:
        """Build the details for one metadati ``Interview`` record.

        Copies ``type``, ``date``, and ``place`` from the record. The interviewer
        and archive ID are not included: the interviewer is a Person ID that the
        caller resolves, and the archive ID goes to ``build_interview_payload`` as
        its own argument. ``urls`` holds the URL IDs that the caller created for
        ``interview.url``, because the record stores the URL as text.
        """
        return cls(
            interview_type=interview.type,
            interview_date=interview.date,
            place=interview.place,
            urls=urls,
        )


def build_interview_payload(
    archive_id: str | None,
    *,
    interviewee: int | None = None,
    interviewer: int | None = None,
    details: InterviewDetails | None = None,
) -> dict[str, Any] | None:
    """Build the canonical Interview payload shared by all importers.

    Returns ``None`` when *archive_id* is blank. ``interviewee`` and ``interviewer``
    are added when they have a value. ``details`` (an ``InterviewDetails``, empty by
    default) supplies the rest: ``interview_type`` and ``place`` are added whenever
    they are not ``None``, and ``urls`` whenever it is non-empty. The archive ID and
    the date are normalized by ``normalize_interview_id`` and
    ``normalize_interview_date``, and an unparseable date is dropped without an error.
    Both importers build the same shape, so ``upsert_interviews`` can merge their
    payloads by archive ID.
    """
    archive_id = normalize_interview_id(archive_id)
    if not archive_id:
        return None
    details = details or InterviewDetails()

    payload: dict[str, Any] = {"archive_id": archive_id}
    if interviewee:
        payload["interviewee"] = interviewee
    if interviewer:
        payload["interviewer"] = interviewer
    if details.interview_type is not None:
        payload["interview_type"] = normalize_interview_type(details.interview_type)
    if details.interview_date is not None:
        normalized_date = normalize_interview_date(details.interview_date)
        if normalized_date:
            payload["date"] = normalized_date
    if details.place is not None:
        payload["place"] = clean_str(details.place)
    if details.urls:
        payload["urls"] = list(details.urls)
    return payload


def parse_interview_id_from_quelle(quelle: str) -> str | None:
    """Extract the interview ID from a quelle Markdown link.

    Used when a Belege row leaves ``interview_id`` blank. The ``quelle`` column
    is expected in this form, with the archive ID in brackets::

        Interviewer Name – [IS_E_00124](https://dgd.ids-mannheim.de/...)

    The bracketed text must be an uppercase prefix, one letter, and digits.
    Numbers without zero-padding, such as ``IS_E_170``, are normalized with
    ``normalize_interview_id``. Blank input and text without such an ID return
    ``None``. ``belege.archive_id_for_row`` is the caller.
    """
    if is_empty(quelle):
        return None
    match = re.search(r"\[([A-Z]+_[A-Z]_\d+)\]", quelle)
    return normalize_interview_id(match.group(1)) if match else None
