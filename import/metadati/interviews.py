"""Interview creation from metadati records.

Each ``Quelle N`` block of a metadati sheet describes one interview. The sheet
parser stores it as an ``Interview`` with the fields ``type``, ``place``, ``date``,
``interviewer``, ``archive_id``, and ``url``. This module turns one such record into
an Interview row. The interviewer's name becomes a Person, and the URL is stored
through ``api_client.get_or_create_url``.

The Interview write is shared with the Belege importer. ``build_interview_payload``
normalizes the record, and ``upsert_interviews`` sends it, both from
``api_client``. The payload is keyed by archive ID, so rerunning an import updates
the existing Interview. ``importer.import_record`` calls ``create_interview`` once
for each source in the record.
"""

from __future__ import annotations

from api_client import (
    InterviewDetails,
    build_interview_payload,
    get_or_create_url,
    upsert_interviews,
)
from metadati.people import get_or_create_person
from metadati.values import parse_name
from models import Interview, PersonRecord
from utils import is_empty

# ---------------------------------------------------------------------------
# Interview
# ---------------------------------------------------------------------------


def create_interview(person_id, interview: Interview):
    """Upsert the Interview for one source record and return its ID.

    ``person_id`` is the interviewee, and ``interview`` is one source record from
    the sheet parser. Person-specific parsing stays here, while archive-ID
    normalization and the Interview write are shared with the Belege importer.
    The steps run in this order: find or create the interviewer Person, create
    the URL, then upsert the Interview. The first two steps also run when the
    record has no archive ID, so such a record can still create an interviewer
    and a URL without an Interview.

    Returns None when the record has no usable archive ID. Raises RuntimeError
    with the API message when the upsert reports an error.
    """
    interviewer_id = None
    if not is_empty(interview.interviewer):
        given, family = parse_name(interview.interviewer)
        interviewer_id = get_or_create_person(
            PersonRecord(given_name=given, family_name=family)
        )

    url_id = get_or_create_url(interview.url) if interview.url else None

    payload = build_interview_payload(
        interview.archive_id,
        interviewee=person_id,
        interviewer=interviewer_id,
        details=InterviewDetails.from_interview(
            interview, urls=[url_id] if url_id else None
        ),
    )
    if not payload:
        return None

    interview_ids, errors = upsert_interviews([payload])
    for error in errors:
        raise RuntimeError(error)
    return interview_ids.get(payload["archive_id"])
