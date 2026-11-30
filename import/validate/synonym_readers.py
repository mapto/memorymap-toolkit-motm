"""Reading and checking the two reviewed synonym files.

``read_location_synonyms`` and ``read_person_synonyms`` parse the JSON with the
strict loader from ``synonyms`` and report the problems that the production
loaders ignore. Both return None when the file cannot be parsed, so the checks
that need the entries are skipped.
"""

from __future__ import annotations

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


def read_location_synonyms(report: Report) -> LocationSynonyms | None:
    """Read the reviewed location synonyms and check them for problems.

    Unknown sections are WARNINGs and are ignored, as the production loader
    ignores them. ``query_overrides`` is a known section whose entries are not
    checked here. The alias, parent, excluded, and reviewed entries get the spacing
    and collision checks. Returns None when ``load_strict_json`` rejects the file,
    and the graph and parent checks are then skipped.
    """
    name = LOCATION_TAXONOMY_SYNONYMS_PATH.name
    data = load_strict_json(LOCATION_TAXONOMY_SYNONYMS_PATH, report)
    if data is None:
        return None
    for section in sorted(set(data) - LOCATION_SECTIONS):
        report.add(WARNING, SYNONYMS, f"{name}: unknown section {section!r} is ignored")
    synonyms = LocationSynonyms(
        aliases=pairs_of(data.get("aliases", {}), name, "aliases", report),
        parents=pairs_of(
            data.get("canonical_parents", {}), name, "canonical_parents", report
        ),
        excluded=items_of(
            data.get("excluded_contains", []), name, "excluded_contains", report
        ),
        reviewed=items_of(
            data.get("reviewed_unmapped", []), name, "reviewed_unmapped", report
        ),
    )
    for pair in [*synonyms.aliases, *synonyms.parents]:
        check_text(report, name, "key", pair.source, punctuation=True)
        check_text(report, name, "target", pair.target, punctuation=True)
    for term in [*synonyms.excluded, *synonyms.reviewed]:
        check_text(report, name, "entry", term, punctuation=False)
    report_collisions(report, name, synonyms.aliases, taxonomy_label_key)
    report_collisions(report, name, synonyms.parents, taxonomy_label_key)
    report_collisions(
        report,
        name,
        [SynonymPair(term, term) for term in synonyms.excluded],
        taxonomy_label_key,
    )
    report_collisions(
        report,
        name,
        [SynonymPair(term, term) for term in synonyms.reviewed],
        taxonomy_label_key,
    )
    return synonyms


def check_metadata_relatives(
    report: Report, file_name: str, section: object, synonyms: PersonSynonyms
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
            f"{file_name}: section 'metadata_relatives' must be a JSON object",
        )
        return
    alias_targets = synonyms.alias_target_keys()
    for workbook, links in section.items():
        pairs = pairs_of(links, file_name, f"metadata_relatives {workbook}", report)
        for link in pairs:
            check_text(
                report, file_name, "relative link", link.source, punctuation=False
            )
            target_key = person_taxonomy_key(link.target)
            if "," not in link.target or target_key not in alias_targets:
                report.add(
                    ERROR,
                    SYNONYMS,
                    f"{file_name}: relative {link.source!r} of {workbook} "
                    f"must link to a reviewed alias target, not {link.target!r}",
                )


def read_person_synonyms(report: Report) -> PersonSynonyms | None:
    """Read the reviewed person synonyms and check them for problems.

    The production loader in ``person_taxonomy.synonyms`` ignores unknown sections
    and keeps the last of a repeated key, so this function reports both. An alias
    target without a comma is a WARNING. A placeholder name part such as
    ``unbekannt`` is an ERROR, because augmentation could create a person with
    that name. Returns None when ``load_strict_json`` rejects the file.
    """
    name = PERSON_TAXONOMY_SYNONYMS_PATH.name
    data = load_strict_json(PERSON_TAXONOMY_SYNONYMS_PATH, report)
    if data is None:
        return None
    for section in sorted(set(data) - PERSON_SECTIONS):
        report.add(WARNING, SYNONYMS, f"{name}: unknown section {section!r} is ignored")
    synonyms = PersonSynonyms(
        aliases=pairs_of(data.get("aliases", {}), name, "aliases", report)
    )
    for pair in synonyms.aliases:
        target = pair.target
        check_text(report, name, "alias key", pair.source, punctuation=True)
        check_text(report, name, "alias target", target, punctuation=True)
        if "," not in target:
            report.add(
                WARNING,
                SYNONYMS,
                f"{name}: alias target {target!r} is not in 'Surname, Given' form",
            )
            continue
        family, given = (part.strip() for part in target.split(",", 1))
        if is_placeholder_name(family) or is_placeholder_name(given):
            report.add(
                ERROR,
                SYNONYMS,
                f"{name}: alias target {target!r} has a placeholder name part",
            )
    check_metadata_relatives(report, name, data.get("metadata_relatives", {}), synonyms)
    report_collisions(report, name, synonyms.aliases, person_taxonomy_key)
    return synonyms
