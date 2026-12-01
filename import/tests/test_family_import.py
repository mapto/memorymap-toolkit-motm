"""Tests for importing the family roles and mapping relatives to them."""

from pathlib import Path

import pytest

from family_taxonomy import augment_family_taxonomy, family_role_key
from family_taxonomy.importing import family_concept_resolver
from family_taxonomy.model import FamilyTaxonomyError
from family_taxonomy.relatives import (
    relative_role_resolver,
    relative_roles,
    relative_roles_for_overview,
)
from models import MetadatiRecord
from person_taxonomy import person_taxonomy_key
from taxonomy import ROOT_KEY, Hierarchy, Taxonomy, TaxonomyError, load_taxonomy
from taxonomy_import import import_family_branch, import_taxonomy
from validate.family import augment_family_dry_run, check_family_relations
from validate.report import ERROR, WARNING, Report

MAXQDA_FILE = (
    Path(__file__).resolve().parents[2] / "data" / "maxqda" / "MAXQDA_Code_System.mmd"
)


class Creator:
    """An idempotent stand-in for ``get_or_create_concept`` that records calls."""

    def __init__(self):
        self.ids = {}
        self.calls = []

    def __call__(self, label, parent_id=None, icon=None, identity=None):
        self.calls.append(label)
        return self.ids.setdefault((label, parent_id), len(self.ids) + 1)


@pytest.fixture(scope="module")
def taxonomy():
    return load_taxonomy(str(MAXQDA_FILE))


@pytest.fixture(scope="module")
def family(taxonomy):
    return augment_family_taxonomy(taxonomy)


@pytest.fixture
def creator():
    return Creator()


@pytest.fixture
def branch(family, creator):
    return import_family_branch(family, creator)


def test_family_branch_import_creates_only_family_nodes(branch):
    top_levels = {node.top_level for node in branch.nodes_by_key.values()}

    assert top_levels == {"F – Familie"}


def test_family_spelling_resolves_to_the_existing_concept(branch):
    mutter = branch.resolve_family_role("Mutter")

    assert mutter is not None
    assert branch.resolve_family_role("Mutter?") == mutter
    assert branch.resolve_family_role("Groeltern m") is not None


def test_unknown_family_spelling_resolves_to_nothing(branch):
    assert branch.resolve_family_role("Antisemitismus") is None
    assert branch.ensure_family_concept("Antisemitismus") is None


def test_supplemental_role_is_created_only_by_ensure(branch, creator):
    assert branch.resolve_family_role("Sohn") is None
    calls_before = len(creator.calls)

    son = branch.ensure_family_concept("Sohn")
    again = branch.ensure_family_concept("Sohn")

    assert son is not None
    assert again == son
    assert branch.resolve_family_role("Sohn") == son
    assert len(creator.calls) == calls_before + 1


def test_supplemental_role_is_created_under_its_parent(branch):
    parent_key = branch.family_keys[family_role_key("K – Kind(er)")]
    branch.ensure_family_concept("Sohn")
    identity = branch.family_keys[family_role_key("Sohn")]

    assert branch.nodes_by_key[identity].parent_key == parent_key
    assert branch.nodes_by_key[identity].label == "Sohn"


def test_role_suffix_creates_the_same_concept_as_the_label(branch):
    assert branch.ensure_family_role_suffix("father") == branch.resolve_family_role(
        "Vater"
    )
    assert branch.ensure_family_role_suffix("self") is None


def test_family_resolver_prefers_family_roles_over_the_fallback(branch):
    resolver = family_concept_resolver(branch, lambda label: -1)

    assert resolver("Groeltern m") == branch.resolve_family_role("Groeltern m")
    assert resolver("Antisemitismus") == -1


def test_family_resolver_creates_supplemental_roles_only_when_asked(branch):
    plain = family_concept_resolver(branch, lambda label: -1)
    creating = family_concept_resolver(branch, lambda label: -1, create=True)

    assert plain("Sohn") == -1
    created = creating("Sohn")
    assert created not in (None, -1)
    assert plain("Sohn") == created


def test_importing_the_full_taxonomy_after_the_branch_reuses_every_family_concept(
    family, creator, branch
):
    full = import_taxonomy(family.taxonomy, creator, family=family)

    for key, node_key in branch.family_keys.items():
        assert full.ids_by_key[full.family_keys[key]] == branch.ids_by_key[node_key]


def test_role_missing_from_the_taxonomy_is_rejected(family, creator):
    other = Taxonomy(
        hierarchy=Hierarchy({ROOT_KEY: ["Zeitangaben"], "Zeitangaben": []})
    )

    with pytest.raises(TaxonomyError, match="not in the F branch"):
        import_taxonomy(other, creator, family=family)


def test_import_without_a_family_resolves_no_roles(creator):
    other = Taxonomy(
        hierarchy=Hierarchy({ROOT_KEY: ["Zeitangaben"], "Zeitangaben": []})
    )

    imported = import_taxonomy(other, creator)

    assert imported.resolve_family_role("Mutter") is None
    assert imported.ensure_family_role_suffix("father") is None


def relative(given_name, family_name, relation):
    return {"given_name": given_name, "family_name": family_name, "relation": relation}


def test_relative_roles_map_the_personae_label_to_the_role(family):
    aliases = {person_taxonomy_key("Ilse Bernhard"): "Bernhard, Ilse"}
    record = MetadatiRecord(family=[relative("Ilse", "Bernhard", "Mutter")])

    assert relative_roles([record], aliases, family) == {"Bernhard, Ilse": "Mutter"}


def test_relative_roles_skip_unknown_relations_and_unknown_people(family):
    aliases = {person_taxonomy_key("Ilse Bernhard"): "Bernhard, Ilse"}
    record = MetadatiRecord(
        family=[
            relative("Ilse", "Bernhard", "Gerda"),
            relative("Max", "Nobody", "Vater"),
            relative("Ilse", "Bernhard", ""),
        ]
    )

    assert relative_roles([record], aliases, family) == {}


def test_relative_roles_keep_the_first_role_of_a_person(family):
    aliases = {person_taxonomy_key("Ilse Bernhard"): "Bernhard, Ilse"}
    record = MetadatiRecord(
        family=[
            relative("Ilse", "Bernhard", "Mutter"),
            relative("Ilse", "Bernhard", "Tante"),
        ]
    )

    assert relative_roles([record], aliases, family) == {"Bernhard, Ilse": "Mutter"}


def test_relative_roles_for_overview_rejects_an_unpaired_workbook(family):
    with pytest.raises(FamilyTaxonomyError, match="No metadata workbook"):
        relative_roles_for_overview({"unrelated.xlsx": ["A"]}, ".", {}, family)


def test_relative_role_resolver_gives_a_role_only_to_known_relatives():
    aliases = {person_taxonomy_key("Ilse Bernhard"): "Bernhard, Ilse"}
    resolver = relative_role_resolver(
        {"Bernhard, Ilse": "Mutter"}, aliases, {"Mutter": 8}.get
    )

    assert resolver("Ilse Bernhard") == 8
    assert resolver("Alfred Neumark") is None


def test_unknown_relation_is_reported_as_a_warning(family):
    report = Report()
    records = {
        "metadati_a.xlsx": MetadatiRecord(
            family=[relative("A", "B", "Gerda"), relative("C", "D", "Mutter")]
        ),
        "metadati_b.xlsx": MetadatiRecord(family=[relative("E", "F", "Gerda")]),
    }

    check_family_relations(report, family, records)

    assert [(f.severity, f.code, f.value) for f in report.findings] == [
        (WARNING, "FAMILY-RELATION-UNKNOWN", "Gerda")
    ]
    assert report.findings[0].uses == ("metadati_a.xlsx", "metadati_b.xlsx")


def test_blank_relations_and_a_failed_augmentation_report_nothing(family):
    report = Report()
    records = {"metadati_a.xlsx": MetadatiRecord(family=[relative("A", "B", "")])}

    check_family_relations(report, family, records)
    check_family_relations(report, None, records)

    assert report.findings == []


def test_failed_family_augmentation_is_an_error(taxonomy):
    report = Report()
    other = Taxonomy(
        hierarchy=Hierarchy({ROOT_KEY: ["Zeitangaben"], "Zeitangaben": []})
    )

    assert augment_family_dry_run(report, other) is None
    assert [(f.severity, f.code) for f in report.findings] == [
        (ERROR, "FAMILY-AUGMENT-FAILED")
    ]


def test_successful_family_augmentation_reports_nothing(taxonomy):
    report = Report()

    assert augment_family_dry_run(report, taxonomy) is not None
    assert report.findings == []
