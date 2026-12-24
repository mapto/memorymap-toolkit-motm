"""HTTP session, login, and retrying request helpers for the Django REST API.

``api_client`` re-exports these names and builds its get-or-create functions on
them. Call ``login()`` once before any request. It stores the session cookie and
the CSRF header that the ``api_*`` helpers send on every call. Those helpers
retry dropped connections, for example while the development server reloads.
Tests patch ``api_http._retry`` to skip the waiting, and patch ``api_client``
names to stub whole requests.
"""

from __future__ import annotations

import os
import time
from collections.abc import Callable, Mapping, Sequence
from typing import Any

import requests
from requests.exceptions import ConnectionError as ReqConnectionError

BASE_URL = os.environ.get("MMT_API_URL", "http://localhost:8000/en/motm/api")
LOGIN_URL = os.environ.get("MMT_LOGIN_URL", "http://localhost:8000/admin/login/")

SESSION = requests.Session()

_MAX_RETRIES = 5
_RETRY_DELAY = 3  # seconds


def _retry[T](fn: Callable[..., T], *args: object, **kwargs: object) -> T:
    """Retry *fn* on connection errors (e.g. Django auto-reload).

    Connection errors, chunked-encoding errors, and ``ConnectionResetError``
    make the function wait ``_RETRY_DELAY`` seconds and try again, for up to
    ``_MAX_RETRIES`` attempts. The last error is re-raised if every attempt
    fails. HTTP error statuses are not retried; callers check them with
    ``raise_for_status()``.

    An import runs for minutes against the development server, which drops
    connections while Django reloads. Without this wrapper one reload would
    abort the run partway through. A request that reached the server before
    the connection dropped is sent again, so a retried POST can create a
    duplicate record.
    """
    for attempt in range(1, _MAX_RETRIES + 1):
        try:
            return fn(*args, **kwargs)
        except (
            ReqConnectionError,
            requests.exceptions.ChunkedEncodingError,
            ConnectionResetError,
        ) as exc:
            if attempt == _MAX_RETRIES:
                raise
            print(
                f"  \u21bb connection lost (attempt {attempt}/{_MAX_RETRIES}), "
                f"retrying in {_RETRY_DELAY}s \u2026 ({exc.__class__.__name__})"
            )
            time.sleep(_RETRY_DELAY)
    raise RuntimeError("unreachable")  # keeps pyright happy


def login(username: str = "admin", password: str = "admin") -> bool:
    """Authenticate with the Django admin and configure CSRF headers.

    Sends a GET and then a POST to ``LOGIN_URL``, then sets ``X-CSRFToken`` and
    ``Referer`` headers on ``SESSION`` so that later write requests carry the
    CSRF token. The defaults are ``admin`` and ``admin``, which is what the
    notebooks use when they call ``login()`` with no arguments. Prints
    ``Authenticated`` or ``Login failed`` and returns ``True`` only when a
    ``sessionid`` cookie was set. A missing ``csrftoken`` cookie raises
    ``KeyError``; network errors from ``requests`` propagate.
    """
    SESSION.get(LOGIN_URL)
    SESSION.post(
        LOGIN_URL,
        data={
            "username": username,
            "password": password,
            "csrfmiddlewaretoken": SESSION.cookies["csrftoken"],
            "next": "/admin/",
        },
    )
    SESSION.headers["X-CSRFToken"] = SESSION.cookies.get("csrftoken") or ""
    SESSION.headers["Referer"] = LOGIN_URL
    ok = bool(SESSION.cookies.get("sessionid"))
    print("Authenticated" if ok else "Login failed")
    return ok


# ---------------------------------------------------------------------------
# Generic REST helpers
# ---------------------------------------------------------------------------


# Returns parsed JSON: a list endpoint gives a list, a detail URL gives one object.
def api_get(
    endpoint: str, params: Mapping[str, object] | None = None
) -> Any:  # noqa: ANN401
    """Return all objects from a list endpoint, or one detail body.

    ``endpoint`` is relative to ``BASE_URL`` and ``params`` holds query filters
    such as ``{"search": name}``. A single request returns only one page, so the
    helper asks for up to 10000 rows and follows the DRF ``next`` links until
    the list is complete. Query parameters go on the first request only, because
    each ``next`` link already carries them. A response without a ``results``
    key, such as a plain list or a single object from ``persons/<id>``, is
    returned as parsed JSON unchanged. Error statuses raise ``HTTPError``.
    """
    request_params: dict[str, object] | None = dict(params or {})
    request_params.setdefault("limit", 10000)
    url = f"{BASE_URL}/{endpoint}/"
    results = []

    while url:
        resp = _retry(SESSION.get, url, params=request_params)
        resp.raise_for_status()
        data = resp.json()
        if not isinstance(data, dict) or "results" not in data:
            return data
        results.extend(data["results"])
        url = data.get("next")
        # DRF's next URL already contains the original query parameters.
        request_params = None

    return results


# Returns parsed JSON: a dict for a created object, a list for a concept create.
def api_post(
    endpoint: str, payload: Mapping[str, object], fail_on_error: bool = True
) -> Any:  # noqa: ANN401
    """Create one object at *endpoint* and return the parsed JSON response.

    An error status makes the function print the response body before raising
    or returning. For validation errors that body names the rejected field,
    which ``raise_for_status()`` alone would hide. With ``fail_on_error=False``
    the function returns ``None`` instead of raising, for callers that can skip a
    rejected record, such as ``events.py`` and ``locations/entities.py``. With the
    default ``True``, an error status raises ``HTTPError``. Connection errors are
    retried by ``_retry``.
    """
    resp = _retry(SESSION.post, f"{BASE_URL}/{endpoint}/", json=payload)
    if resp.status_code >= 400:
        error_msg = f"API Error {resp.status_code}: {resp.text}"
        print(f"  ⚠️ {error_msg}")
        if not fail_on_error:
            return None
    resp.raise_for_status()
    return resp.json()


def api_patch(
    endpoint: str, obj_id: int | str, payload: Mapping[str, object]
) -> dict[str, Any]:
    resp = _retry(SESSION.patch, f"{BASE_URL}/{endpoint}/{obj_id}/", json=payload)
    resp.raise_for_status()
    return resp.json()


def api_delete(endpoint: str, obj_id: int | str) -> None:
    resp = _retry(SESSION.delete, f"{BASE_URL}/{endpoint}/{obj_id}/")
    resp.raise_for_status()


def api_bulk_upsert(
    endpoint: str, items: Sequence[Mapping[str, object]]
) -> dict[str, Any]:
    """Create or update many objects in one request.

    The request goes to the viewset's ``bulk_upsert`` action. Each item is
    matched against its ``bulk_lookup_field``, compared case-insensitively on the
    server. A match is updated and any other item is created. One request
    replaces a POST per row, which avoids a round trip for every record and lets
    a rerun update rows in place. Per-item failures do not raise; they are listed
    under ``errors``, next to ``created``, ``updated``, ``created_items``, and
    ``updated_items`` in the returned dict.
    """
    resp = _retry(
        SESSION.post, f"{BASE_URL}/{endpoint}/bulk_upsert/", json={"items": items}
    )
    resp.raise_for_status()
    return resp.json()


def api_bulk_update(
    endpoint: str, items: Sequence[Mapping[str, object]]
) -> dict[str, Any]:
    """Update many objects by ID in one request.

    The request goes to the ``bulk_update`` action. Each item must include its
    database ``id``, and the other fields are applied as a partial update. Items
    without an ``id``, or with an ID the server does not know, are reported under
    ``errors`` rather than raised. Callers already hold the IDs, as
    ``locations/db.py`` does when it sets each location's region, so no lookup is
    needed. The returned dict holds ``updated``, ``errors``, and ``updated_items``.
    """
    resp = _retry(
        SESSION.patch, f"{BASE_URL}/{endpoint}/bulk_update/", json={"items": items}
    )
    resp.raise_for_status()
    return resp.json()


def api_bulk_create(
    endpoint: str, items: Sequence[Mapping[str, object]]
) -> dict[str, Any]:
    """Create many objects in one request (no matching/upsert).

    Nothing is matched, so sending the same batch twice creates duplicates. Use
    it only when every item is known to be new; ``api_bulk_upsert`` is the
    idempotent choice. Per-item failures are listed under ``errors`` rather than
    raised. The returned dict holds ``created``, ``errors``, and ``items``. No
    module in ``import/`` calls this helper yet.
    """
    resp = _retry(
        SESSION.post, f"{BASE_URL}/{endpoint}/bulk_create/", json={"items": items}
    )
    resp.raise_for_status()
    return resp.json()
