"""Findings, the statistics collector, and the report that renders them.

Every check receives one ``Report``. It adds a ``Finding`` for each problem and
fills the counters in ``Report.stats``. A finding names the offending value, where
it is in the sources, and every use of it, so a reader can jump to the cell or the
JSON line. Counts do not appear among the findings: ``Report.render`` prints them
once, in the ``Validated data`` block before the final summary.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from typing import Sequence, TypedDict, Unpack

ERROR = "ERROR"
WARNING = "WARNING"
SEVERITIES = (ERROR, WARNING)

FILES = "Files"
HEADERS = "Headers"
TAXONOMY = "Taxonomy"
SYNONYMS = "Synonym files"
PLACES = "Places"
PERSONS = "Persons"
FAMILY = "Family roles"
SHEETS = "Chronotopi sheets"
VALUES = "Chronotopi values"
BIOGRAPHIES = "Biographies"
SECTIONS = (
    FILES,
    HEADERS,
    TAXONOMY,
    SYNONYMS,
    PLACES,
    PERSONS,
    FAMILY,
    SHEETS,
    VALUES,
    BIOGRAPHIES,
)

OUTCOME_DIRECT = "direct"
OUTCOME_SUPPLEMENTAL = "supplemental"
OUTCOME_UNMAPPED = "unmapped"
OUTCOME_FAILED = "failed"

DEFAULT_LIMIT = 15


@dataclass(frozen=True)
class Finding:
    """One problem, with its severity, section, and the place it was found.

    ``severity`` is ``ERROR`` or ``WARNING``, ``code`` is a short stable name such
    as ``PLACE-UNRESOLVED``, and ``section`` is one of ``SECTIONS``. ``value`` is
    the offending name or key. ``where`` locates a single occurrence, for example
    ``file [sheet] row 5, column place_name``. ``uses`` lists every occurrence of
    a value that appears in several places, and is never capped. ``reason`` says
    what is wrong, and ``hint`` points to a likely fix. Only ERROR findings change
    the exit status of ``main``.
    """

    severity: str
    section: str
    code: str
    reason: str
    value: str = ""
    where: str = ""
    uses: tuple[str, ...] = ()
    hint: str = ""


class FindingFields(TypedDict, total=False):
    """The optional fields of a finding, as keyword arguments of ``Report.add``."""

    value: str
    where: str
    uses: Sequence[str]
    hint: str


@dataclass
class Stats:
    """Counters that the checks fill and ``render`` prints in one block.

    Each counter is set by the check that sees the data: sheet and row counts by
    the sheet checks, event and location counts by the place check, dropped values
    by the value checks, and so on. ``None`` marks a counter whose check did not
    run, so the block can say so instead of showing a misleading zero.
    """

    workbooks: int = 0
    sheets_loaded: int = 0
    sheets_skipped: int = 0
    data_rows: int = 0
    events_prepared: int = 0
    events_skipped: int = 0
    locations: Counter[str] = field(default_factory=Counter)
    dropped_values: Counter[str] = field(default_factory=Counter)
    dropped_cells: Counter[str] = field(default_factory=Counter)
    spaced_cells: Counter[str] = field(default_factory=Counter)
    taxonomy_keys: int | None = None
    synonym_entries: dict[str, int] = field(default_factory=dict)
    metadata_records: int = 0
    persons_checked: int = 0
    persons_resolved: int = 0
    biography_people: int | None = None

    def lines(self) -> list[str]:
        """Return the lines of the ``Validated data`` block."""
        found = self.locations
        lines = [
            f"workbooks: {self.workbooks} chronotopi workbooks; sheets: "
            f"{self.sheets_loaded} loaded, {self.sheets_skipped} skipped by design "
            "(names starting with '_'); data rows with an event or a place: "
            + str(self.data_rows),
            f"events: {self.events_prepared} prepared, {self.events_skipped} skipped",
            f"locations: {sum(found.values())} distinct: "
            f"{found[OUTCOME_DIRECT]} direct, {found[OUTCOME_SUPPLEMENTAL]} supplemental, "
            f"{found[OUTCOME_UNMAPPED]} reviewed as unmapped, "
            f"{found[OUTCOME_FAILED]} cannot be placed",
            _counter_line(
                "dropped values (no taxonomy concept; distinct values)",
                self.dropped_values,
                self.dropped_cells,
            ),
            _counter_line("cells with outer spaces", self.spaced_cells),
            "dry-run taxonomy keys: "
            + ("not run" if self.taxonomy_keys is None else str(self.taxonomy_keys)),
            "synonym entries: "
            + (
                ", ".join(f"{name} {count}" for name, count in self.synonym_entries.items())
                or "none read"
            ),
            f"metadata records: {self.metadata_records}; sheet names resolved to a person: "
            f"{self.persons_resolved} of {self.persons_checked}",
            "people with validated biography facts: "
            + ("not run" if self.biography_people is None else str(self.biography_people)),
        ]
        return lines


def _counter_line(
    label: str, counts: Counter[str], cells: Counter[str] | None = None
) -> str:
    """Return ``label: total (column n, ...)`` for a per-column counter."""
    if not counts:
        return f"{label}: 0"
    parts = []
    for column in sorted(counts):
        extra = f" in {cells[column]} cells" if cells is not None else ""
        parts.append(f"{column} {counts[column]}{extra}")
    return f"{label}: {sum(counts.values())} ({', '.join(parts)})"


class Report:
    """Collects findings and statistics, and renders them grouped by section.

    ``main`` creates one ``Report``, passes it to each check, and prints
    ``render`` once at the end. Keeping the findings in a list lets ``render``
    cap each severity list and count the errors for the exit status.
    """

    def __init__(self) -> None:
        self.findings: list[Finding] = []
        self.stats = Stats()

    def add(
        self,
        severity: str,
        section: str,
        code: str,
        reason: str,
        **fields: Unpack[FindingFields],
    ) -> None:
        """Add one finding; ``fields`` may set value, where, uses, and hint."""
        self.findings.append(
            Finding(
                severity,
                section,
                code,
                reason,
                value=fields.get("value", ""),
                where=fields.get("where", ""),
                uses=tuple(fields.get("uses", ())),
                hint=fields.get("hint", ""),
            )
        )

    def count(self, severity: str) -> int:
        return sum(finding.severity == severity for finding in self.findings)

    def render(self, limit: int | None) -> str:
        """Return the report text: findings by section, the data block, the totals.

        Every section is printed, with ``no findings`` when it is empty. When
        ``limit`` is set, each section shows at most that many findings per
        severity, then a line that points to ``--all``. The uses of a shown
        finding are always listed in full. The ``Validated data`` block gives the
        counts, and the last line gives the error and warning totals.
        """
        lines: list[str] = []
        for section in SECTIONS:
            found = [finding for finding in self.findings if finding.section == section]
            lines.append(f"== {section}")
            if not found:
                lines.append("  no findings")
            for severity in SEVERITIES:
                matching = [finding for finding in found if finding.severity == severity]
                shown = matching if limit is None else matching[:limit]
                for finding in shown:
                    lines.extend(_block(finding))
                if len(shown) < len(matching):
                    lines.append(
                        f"  {severity}: ... {len(matching) - len(shown)} more (use --all)"
                    )
        lines.append("== Validated data")
        lines.extend(f"  {line}" for line in self.stats.lines())
        lines.append(
            f"Summary: {self.count(ERROR)} errors, {self.count(WARNING)} warnings"
        )
        return "\n".join(lines)


def _block(finding: Finding) -> list[str]:
    """Return the printed lines of one finding: a header, then the filled fields."""
    lines = [f"  {finding.severity} {finding.code}"]
    if finding.value:
        lines.append(f"    value:  {_one_line(finding.value)}")
    if finding.where:
        lines.append(f"    where:  {finding.where}")
    if finding.uses:
        lines.append(f"    uses:   {finding.uses[0]}")
        lines.extend(f"            {use}" for use in finding.uses[1:])
    lines.append(f"    reason: {finding.reason}")
    if finding.hint:
        lines.append(f"    hint:   {finding.hint}")
    return lines


def _one_line(text: str) -> str:
    return text.replace("\n", "\\n")
