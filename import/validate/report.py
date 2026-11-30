"""Findings and the report that collects them.

Every check receives one ``Report`` and adds ``Finding`` entries to it. The
section names below group the findings in the printed report.
"""

from __future__ import annotations

from dataclasses import dataclass

ERROR = "ERROR"
WARNING = "WARNING"
INFO = "INFO"
SEVERITIES = (ERROR, WARNING, INFO)

FILES = "Files"
HEADERS = "Headers"
TAXONOMY = "Taxonomy"
SYNONYMS = "Synonym files"
PLACES = "Places"
PERSONS = "Persons"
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
    SHEETS,
    VALUES,
    BIOGRAPHIES,
)

DEFAULT_LIMIT = 15


@dataclass(frozen=True)
class Finding:
    """One problem or note, with its severity and the section it belongs to.

    ``severity`` is ``ERROR``, ``WARNING``, or ``INFO``, and ``section`` is one
    of ``SECTIONS``. Checks add findings through ``Report.add``. Only ERROR
    findings change the exit status of ``main``; the others are printed for
    review.
    """

    severity: str
    section: str
    message: str


class Report:
    """Collects findings and renders them grouped by section.

    ``main`` creates one ``Report``, passes it to each check, and prints
    ``render`` once at the end. Keeping the findings in a list lets ``render``
    cap each severity list and count the errors for the exit status.
    """

    def __init__(self) -> None:
        self.findings: list[Finding] = []

    def add(self, severity: str, section: str, message: str) -> None:
        self.findings.append(Finding(severity, section, message))

    def count(self, severity: str) -> int:
        return sum(finding.severity == severity for finding in self.findings)

    def render(self, limit: int | None) -> str:
        """Return the report text, with findings grouped by section and severity.

        Every section is printed, with ``no findings`` when it is empty. When
        ``limit`` is set, each section shows at most that many messages per
        severity, then a line that points to ``--all``. The last line gives the
        error, warning, and note counts.
        """
        lines: list[str] = []
        for section in SECTIONS:
            found = [finding for finding in self.findings if finding.section == section]
            lines.append(f"== {section}")
            if not found:
                lines.append("  no findings")
            for severity in SEVERITIES:
                messages = [
                    finding.message for finding in found if finding.severity == severity
                ]
                shown = messages if limit is None else messages[:limit]
                lines.extend(f"  {severity}: {message}" for message in shown)
                if len(shown) < len(messages):
                    lines.append(
                        f"  {severity}: ... {len(messages) - len(shown)} more (use --all)"
                    )
        lines.append(
            f"Summary: {self.count(ERROR)} errors, {self.count(WARNING)} warnings, {self.count(INFO)} notes"
        )
        return "\n".join(lines)
