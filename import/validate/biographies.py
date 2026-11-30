"""Check of the person biographies that the chronotopi sheets imply."""

from __future__ import annotations

from person_biography import (
    PersonBiographyConflictError,
    PersonBiographyError,
    build_person_biography_plan,
)
from validate import paths
from validate.report import BIOGRAPHIES, ERROR, Report
from validate.sheets import ChronotopiData


def check_biographies(report: Report, chrono: ChronotopiData) -> None:
    """Run the biography planner over the chronotopi sheets and report its outcome.

    The planner checks each person's biographical facts against the metadata
    workbook for the same chronotopi workbook. It makes no API calls and writes
    nothing. Each conflict it finds is one ERROR, marked as not fixed. Any other
    planner error, such as a missing association, is one ERROR. On success, the
    number of people with validated facts goes to the statistics.
    """
    try:
        plan = build_person_biography_plan(
            chrono.overview, chrono.frame, paths.SOURCE_DIR
        )
    except PersonBiographyConflictError as exc:
        for conflict in exc.conflicts:
            report.add(
                ERROR,
                BIOGRAPHIES,
                "BIO-CONFLICT",
                f"{conflict} (reported only; not fixed)",
            )
        return
    except PersonBiographyError as exc:
        report.add(ERROR, BIOGRAPHIES, "BIO-PLAN-FAILED", str(exc))
        return
    report.stats.biography_people = len(plan)
