"""Checks of the chronotopi value columns that map to taxonomy concepts.

The concept columns and the date label are resolved with the dry-run importer.
The date certainty and precision columns are checked against fixed vocabularies.
Each distinct bad value is one finding that lists every cell that holds it.
"""

from __future__ import annotations

import difflib
from collections import defaultdict
from dataclasses import dataclass
from typing import Any, Callable, Mapping, Sequence

from taxonomy import TaxonomyError, _label_key
from taxonomy_import import TaxonomyImport
from validate.report import ERROR, VALUES, WARNING, Report
from validate.rows import TIME_COLUMN, cell, has_outer_spaces, use_of

CERTAINTY_VALUES = frozenset(
    {"certain", "estimated", "probable", "uncertain", "disputed", "unknown"}
)
PRECISION_VALUES = frozenset({"day", "month", "year", "range", "after", "unknown"})
ENUM_COLUMNS: dict[str, frozenset[str]] = {
    "date_certainty": CERTAINTY_VALUES,
    "date_precision": PRECISION_VALUES,
}
CONCEPT_COLUMNS = ("event_type", "transport_mode", "place_category")


@dataclass(frozen=True)
class ColumnRules:
    """How one value column is checked.

    ``allowed`` is the fixed vocabulary, or None for a taxonomy column. ``resolve``
    is the dry-run lookup, or None when there is no importer. ``labels`` maps
    normalized taxonomy labels to their display form, for suggestions.
    """

    allowed: frozenset[str] | None
    resolve: Callable[[str], int | None] | None
    labels: Mapping[str, str]


def closest_label(value: str, labels: Mapping[str, str]) -> str | None:
    """Suggest the taxonomy label closest to a value that matches nothing.

    Only a close match is suggested: the normalized value must reach a similarity
    of 0.85 with a normalized label. A value with no near neighbour is counted as
    dropped instead. ``labels`` maps normalized labels to their display form.

    >>> closest_label("Gebuurt", {"geburt": "Geburt"})
    'Geburt'
    >>> closest_label("Reise", {"geburt": "Geburt"}) is None
    True
    """
    matches = difflib.get_close_matches(
        _label_key(value), list(labels), n=1, cutoff=0.85
    )
    return labels[matches[0]] if matches else None


def _report_spelling_variants(
    report: Report, column: str, uses: Mapping[str, Sequence[str]]
) -> None:
    """Report the values that differ only in case, dashes, or spacing, as one group."""
    grouped: defaultdict[str, list[str]] = defaultdict(list)
    for value in uses:
        grouped[_label_key(value)].append(value)
    for forms in grouped.values():
        if len(forms) > 1:
            report.add(
                WARNING,
                VALUES,
                "VALUE-SPELLING-VARIANTS",
                f"{column} has spelling variants of one value",
                value=" | ".join(repr(form) for form in sorted(forms)),
                uses=[use for form in sorted(forms) for use in uses[form]],
                hint="use one spelling",
            )


def _check_layout(
    report: Report, column: str, value: str, uses: Sequence[str]
) -> bool:
    """Report a multi-line value or a URL, and return True when no further check applies."""
    if "\n" in value:
        report.add(
            WARNING,
            VALUES,
            "VALUE-MULTILINE",
            f"{column} holds a multi-line value, which is not split and matches nothing",
            value=value,
            uses=uses,
        )
        return True
    if value.startswith(("http://", "https://")):
        report.add(
            WARNING,
            VALUES,
            "VALUE-URL",
            f"{column} holds a URL in a value column",
            value=value,
            uses=uses,
        )
        return True
    return False


def _check_resolution(
    report: Report,
    column: str,
    value: str,
    uses: Sequence[str],
    rules: ColumnRules,
) -> None:
    """Look up one value in the dry-run taxonomy and report the outcome.

    An ambiguous value is an ERROR. A value with no concept gets a WARNING that
    suggests the closest label when one is close enough. A value with no close
    label is dropped by the import and only counted in the statistics. A column
    without a lookup is skipped.
    """
    if rules.resolve is None:
        return
    try:
        found = rules.resolve(value)
    except TaxonomyError as exc:
        report.add(
            ERROR,
            VALUES,
            "VALUE-AMBIGUOUS",
            f"{column} value is ambiguous in the taxonomy ({exc})",
            value=value,
            uses=uses,
        )
        return
    if found is not None:
        return
    suggestion = closest_label(value, rules.labels)
    if suggestion:
        report.add(
            WARNING,
            VALUES,
            "VALUE-NOT-A-LABEL",
            f"{column} value is not a taxonomy label",
            value=value,
            uses=uses,
            hint=f"closest label: {suggestion!r}",
        )
        return
    report.stats.dropped_values[column] += 1
    report.stats.dropped_cells[column] += len(uses)


def _time_period_resolver(importer: TaxonomyImport) -> Callable[[str], int | None]:
    """Return a lookup that only reports ambiguous date labels.

    The import creates a missing Zeitangaben concept from the row's dates, so an
    unknown label is not dropped and is not reported. A label that names several
    nodes still raises ``TaxonomyError``.
    """

    def resolve(label: str) -> int | None:
        found = importer.resolve_time_period(label)
        return 0 if found is None else found

    return resolve


def check_column(
    report: Report,
    column: str,
    uses: Mapping[str, Sequence[str]],
    rules: ColumnRules,
) -> None:
    """Check one column's distinct values: spelling, layout, vocabulary, taxonomy.

    ``uses`` maps each distinct value to the locations of the cells that hold it.
    Values that differ only in case, dashes, or spacing are reported together as
    spelling variants. Multi-line values match nothing, so each is a WARNING, and
    so is each URL in a value column. A column with an ``allowed`` vocabulary is
    checked against it. Otherwise each value goes to ``rules.resolve``, the dry-run
    lookup, and a value it finds ambiguous is an ERROR. A value it cannot resolve
    gets a closest-label WARNING from ``rules.labels``, or is counted as dropped in
    the statistics.
    """
    _report_spelling_variants(report, column, uses)
    for value in sorted(uses):
        if _check_layout(report, column, value, uses[value]):
            continue
        if rules.allowed is None:
            _check_resolution(report, column, value, uses[value], rules)
        elif value not in rules.allowed:
            report.add(
                WARNING,
                VALUES,
                "VALUE-OUTSIDE-VOCABULARY",
                f"{column} value is outside the vocabulary",
                value=value,
                uses=uses[value],
                hint=f"allowed: {', '.join(sorted(rules.allowed))}",
            )


def check_values(
    report: Report,
    rows: Sequence[Mapping[Any, Any]],
    columns: Sequence[str],
    importer: TaxonomyImport | None,
    labels: Mapping[str, str],
) -> None:
    """Check the value columns that map to taxonomy concepts or fixed vocabularies.

    The concept columns (event type, transport mode, place category) and the date
    label are checked against the dry-run importer. The date certainty and date
    precision columns are checked against their fixed vocabularies. Only columns
    present in ``columns`` are checked. Cells with leading or trailing spaces are
    counted in the statistics. Without an importer, the taxonomy lookups are
    skipped, and only the vocabulary and text checks run.
    """
    for column in (*CONCEPT_COLUMNS, TIME_COLUMN, *ENUM_COLUMNS):
        if column not in columns:
            continue
        uses: dict[str, list[str]] = {}
        for row in rows:
            value = cell(row, column)
            if value:
                uses.setdefault(value, []).append(use_of(row, column))
            if has_outer_spaces(row.get(column)):
                report.stats.spaced_cells[column] += 1
        allowed = ENUM_COLUMNS.get(column)
        resolve: Callable[[str], int | None] | None = None
        if allowed is None and importer is not None:
            resolve = (
                _time_period_resolver(importer)
                if column == TIME_COLUMN
                else importer.resolve_concept
            )
        rules = ColumnRules(allowed=allowed, resolve=resolve, labels=labels)
        check_column(report, column, uses, rules)
