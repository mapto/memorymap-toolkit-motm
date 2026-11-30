"""Reading and checking the two reviewed synonym files.

``read_location_synonyms`` and ``read_person_synonyms`` parse the JSON with the
strict loader from ``synonyms`` and report the problems that the production
loaders ignore. Both return None when the file cannot be parsed, so the checks
that need the entries are skipped.
"""

from __future__ import annotations

from pathlib import Path

from locations import LOCATION_TAXONOMY_SYNONYMS_PATH, taxonomy_label_key
from person_taxonomy import (
    PERSON_TAXONOMY_SYNONYMS_PATH,
    is_placeholder_name,
    person_taxonomy_key,
)
from validate.report import ERROR, SYNONYMS, WARNING, Report
from validate.synonyms import (
    LocationSynonyms,
    PersonSynonyms,
    SynonymPair,
    check_text,
    items_of,
    key_lines,
    key_location,
    load_strict_json,
    pairs_of,
    report_collisions,
)

LOCATION_SECTIONS = frozenset(
    {
        "aliases",
        "canonical_parents",
        "excluded_contains",
        "query_overrides",
        "reviewed_unmapped",
    }
)
PERSON_SECTIONS = frozenset({"aliases", "metadata_relatives"})


def _warn_unknown_sections(
    report: Report, path: Path, data: dict, known: frozenset[str]
) -> None:
    """Warn about each top-level section that the production loader ignores."""
    for section in sorted(set(data) - known):
        lines = key_lines(path, section)
        report.add(
            WARNING,
            SYNONYMS,
            "SYN-UNKNOWN-SECTION",
            "the section is unknown and is ignored",
            value=section,
            where=f"{path.name} line {lines[0]}" if lines else path.name,
        )


def read_location_synonyms(report: Report) -> LocationSynonyms | None:
    """Read the reviewed location synonyms and check them for problems.

    Unknown sections are WARNINGs and are ignored, as the production loader
    ignores them. ``query_overrides`` is a known section whose entries are not
    checked here. The alias, parent, excluded, and reviewed entries get the spacing
    and collision checks. Returns None when ``load_strict_json`` rejects the file,
    and the graph and parent checks are then skipped.
    """
    path = LOCATION_TAXONOMY_SYNONYMS_PATH
    data = load_strict_json(path, report)
    if data is None:
        return None
    _warn_unknown_sections(report, path, data, LOCATION_SECTIONS)
    synonyms = LocationSynonyms(
        aliases=pairs_of(data.get("aliases", {}), path, "aliases", report),
        parents=pairs_of(
            data.get("canonical_parents", {}), path, "canonical_parents", report
        ),
        excluded=items_of(
            data.get("excluded_contains", []), path, "excluded_contains", report
        ),
        reviewed=items_of(
            data.get("reviewed_unmapped", []), path, "reviewed_unmapped", report
        ),
    )
    for section, pairs in (
        ("aliases", synonyms.aliases),
        ("canonical_parents", synonyms.parents),
    ):
        for pair in pairs:
            where = key_location(path, section, pair.source)
            check_text(report, where, "key", pair.source, punctuation=True)
            check_text(report, where, "target", pair.target, punctuation=True)
        report_collisions(report, path, section, pairs, taxonomy_label_key)
    for section, terms in (
        ("excluded_contains", synonyms.excluded),
        ("reviewed_unmapped", synonyms.reviewed),
    ):
        for term in terms:
            where = key_location(path, section, term)
            check_text(report, where, "entry", term, punctuation=False)
        report_collisions(
            report,
            path,
            section,
            [SynonymPair(term, term) for term in terms],
            taxonomy_label_key,
        )
    report.stats.synonym_entries["location aliases"] = len(synonyms.aliases)
    report.stats.synonym_entries["canonical parents"] = len(synonyms.parents)
    report.stats.synonym_entries["excluded terms"] = len(synonyms.excluded)
    report.stats.synonym_entries["reviewed unmapped"] = len(synonyms.reviewed)
    return synonyms


def check_metadata_relatives(
    report: Report, path: Path, section: object, synonyms: PersonSynonyms
) -> None:
    """Check that relative links point at a reviewed 'Surname, Given' alias target.

    ``metadata_relatives`` maps each metadata workbook to its relative links. A
    link target must contain a comma and must equal the target of some alias, so
    the link names a person that the reviewed aliases already use. A section that
    is not a JSON object is an ERROR, and each link that breaks the rule is an
    ERROR that names the relative.
    """
    if not isinstance(section, dict):
        report.add(
            ERROR,
            SYNONYMS,
            "SYN-SECTION-TYPE",
            "the section must be a JSON object",
            value="metadata_relatives",
            where=path.name,
        )
        return
    alias_targets = synonyms.alias_target_keys()
    for workbook, links in section.items():
        label = f"metadata_relatives {workbook}"
        pairs = pairs_of(links, path, label, report, anchor=workbook)
        for link in pairs:
            where = key_location(path, label, link.source, anchor=workbook)
            check_text(report, where, "relative link", link.source, punctuation=False)
            target_key = person_taxonomy_key(link.target)
            if "," not in link.target or target_key not in alias_targets:
                report.add(
                    ERROR,
                    SYNONYMS,
                    "SYN-RELATIVE-TARGET",
                    f"the relative must link to a reviewed alias target, not {link.target!r}",
                    value=link.source,
                    where=where,
                    hint="use the target of an entry in aliases",
                )
    report.stats.synonym_entries["metadata relatives"] = sum(
        len(links) for links in section.values() if isinstance(links, dict)
    )


def read_person_synonyms(report: Report) -> PersonSynonyms | None:
    """Read the reviewed person synonyms and check them for problems.

    The production loader in ``person_taxonomy.synonyms`` ignores unknown sections
    and keeps the last of a repeated key, so this function reports both. An alias
    target without a comma is a WARNING. A placeholder name part such as
    ``unbekannt`` is an ERROR, because augmentation could create a person with
    that name. Returns None when ``load_strict_json`` rejects the file.
    """
    path = PERSON_TAXONOMY_SYNONYMS_PATH
    data = load_strict_json(path, report)
    if data is None:
        return None
    _warn_unknown_sections(report, path, data, PERSON_SECTIONS)
    synonyms = PersonSynonyms(
        aliases=pairs_of(data.get("aliases", {}), path, "aliases", report)
    )
    for pair in synonyms.aliases:
        where = key_location(path, "aliases", pair.source)
        check_text(report, where, "alias key", pair.source, punctuation=True)
        check_text(report, where, "alias target", pair.target, punctuation=True)
        _check_alias_target(report, pair, where)
    report.stats.synonym_entries["person aliases"] = len(synonyms.aliases)
    check_metadata_relatives(report, path, data.get("metadata_relatives", {}), synonyms)
    report_collisions(report, path, "aliases", synonyms.aliases, person_taxonomy_key)
    return synonyms


def _check_alias_target(report: Report, pair: SynonymPair, where: str) -> None:
    """Check that an alias target has 'Surname, Given' form without placeholders."""
    target = pair.target
    if "," not in target:
        report.add(
            WARNING,
            SYNONYMS,
            "SYN-TARGET-FORM",
            "the alias target is not in 'Surname, Given' form",
            value=target,
            where=where,
        )
        return
    family, given = (part.strip() for part in target.split(",", 1))
    if is_placeholder_name(family) or is_placeholder_name(given):
        report.add(
            ERROR,
            SYNONYMS,
            "SYN-TARGET-PLACEHOLDER",
            "the alias target has a placeholder name part",
            value=target,
            where=where,
        )
