"""Tests for the canonical family roles of the F (Familie) branch."""

import json
from pathlib import Path

import pytest

from family_taxonomy import (
    FamilyTaxonomyError,
    augment_family_taxonomy,
    family_role_key,
    load_family_taxonomy_synonyms,
)
from metadati import read_person_record
from taxonomy import load_taxonomy

DATA_DIR = Path(__file__).resolve().parents[2] / "data"
MAXQDA_FILE = DATA_DIR / "maxqda" / "MAXQDA_Code_System.mmd"
SOURCE_DIR = DATA_DIR / "nuove schede"
REAL_SYNONYMS = DATA_DIR / "family_taxonomy_synonyms.json"

# Relation labels in the metadati workbooks that deliberately map to no role:
# "Gerda" is a name typed into the relation column, not a relation.
REVIEWED_UNMAPPED_RELATIONS = {"Gerda"}


@pytest.fixture(scope="module")
def taxonomy():
    return load_taxonomy(str(MAXQDA_FILE))


@pytest.fixture(scope="module")
def family(taxonomy):
    return augment_family_taxonomy(taxonomy)


def write_synonyms(tmp_path, **changes):
    """Write a copy of the reviewed synonym file with the given sections replaced."""
    data = json.loads(REAL_SYNONYMS.read_text(encoding="utf-8"))
    data.update(changes)
    path = tmp_path / "family_taxonomy_synonyms.json"
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return path


def test_legacy_duplicates_are_merged_into_unique_labels(taxonomy, family):
    family.taxonomy.validate_unique_labels()

    assert len(family.taxonomy.occurrences) < len(taxonomy.occurrences)


def test_input_taxonomy_is_not_modified(taxonomy):
    before = tuple(taxonomy.occurrences)

    augment_family_taxonomy(taxonomy)

    assert tuple(taxonomy.occurrences) == before


@pytest.mark.parametrize("label", ["Mutter", "Vater", "Vater (+)"])
def test_parent_roles_stay_flat_under_the_family_root(family, label):
    assert family.roles[family_role_key(label)].parent_label == "F – Familie"


def test_code_prefix_and_lost_dash_fold_to_one_key():
    assert family_role_key("S  Schwester") == family_role_key("S – Schwester")
    assert family_role_key("Vater (+)") != family_role_key("Vater")


@pytest.mark.parametrize(
    ("spelling", "label"),
    [
        ("Groeltern m", "Großeltern m"),
        ("Grumutter m", "Großmutter m"),
        ("Familie", "F – Familie"),
        ("2. Mutter", "2. Mutter / Stiefmutter"),
        ("S  Schwester", "S – Schwester"),
        ("Mutter?", "Mutter"),
        ("Cousine", "Cousin/Cousine"),
        ("Verwandte (entfernter)", "Verwandte (entfernter)"),
    ],
)
def test_source_spellings_resolve_to_one_role(family, spelling, label):
    role = family.resolve(spelling)

    assert role is not None
    assert role.label == label


@pytest.mark.parametrize("spelling", ["", "Antisemitismus", "Frau", "Gerda"])
def test_unknown_spellings_resolve_to_nothing(family, spelling):
    assert family.resolve(spelling) is None


@pytest.mark.parametrize(
    ("relation", "label"),
    [
        ("Frau", "Ehefrau"),
        ("Mann", "Ehemann"),
        ("Onkel, mütterlicherseits", "O – Onkel"),
        ("Großvater,  mütterlicherseits", "Großvater m"),
        ("Tante 1 (Schwester der Mutter)", "T – Tante"),
        ("Urgroßvater, väterlicherseits", "Urgroßeltern"),
        ("Großmutter (väterl.)", "Großmutter v"),
    ],
)
def test_metadata_relations_resolve_to_roles(family, relation, label):
    role = family.resolve_relation(relation)

    assert role is not None
    assert role.label == label


def test_unknown_metadata_relation_resolves_to_nothing(family):
    assert family.resolve_relation("Gerda") is None


@pytest.mark.parametrize(
    ("suffix", "label"),
    [
        ("father", "Vater"),
        ("FATHER", "Vater"),
        ("Tante1", "T – Tante"),
        ("sister2", "S – Schwester"),
        ("familie", "F – Familie"),
    ],
)
def test_belege_role_suffixes_resolve_to_roles(family, suffix, label):
    role = family.resolve_suffix(suffix)

    assert role is not None
    assert role.label == label


@pytest.mark.parametrize("suffix", ["self", "00142", ""])
def test_suffixes_without_a_role_resolve_to_nothing(family, suffix):
    assert family.resolve_suffix(suffix) is None


def test_supplemental_roles_hang_under_their_reviewed_parent(family):
    son = family.resolve("Sohn")

    assert son is not None
    assert son.supplemental
    assert son.parent_label == "K – Kind(er)"
    assert not family.resolve("Mutter").supplemental


def test_current_metadata_relations_are_all_mapped_or_reviewed(family):
    unmapped = set()
    for path in sorted(SOURCE_DIR.glob("metadati_*.xlsx")):
        for relative in read_person_record(path).family:
            relation = str(relative.get("relation") or "").strip()
            if relation and family.resolve_relation(relation) is None:
                unmapped.add(relation)

    assert unmapped == REVIEWED_UNMAPPED_RELATIONS


def test_loader_reads_the_reviewed_file():
    synonyms = load_family_taxonomy_synonyms()

    assert synonyms.role_suffixes["father"] == "Vater"
    assert synonyms.canonical_parents["Sohn"] == "K – Kind(er)"


def test_alias_target_outside_the_family_branch_is_rejected(tmp_path, taxonomy):
    aliases = json.loads(REAL_SYNONYMS.read_text(encoding="utf-8"))["aliases"]
    path = write_synonyms(tmp_path, aliases={**aliases, "Oma": "Antisemitismus"})

    with pytest.raises(FamilyTaxonomyError, match="not a family role"):
        augment_family_taxonomy(taxonomy, load_family_taxonomy_synonyms(path))


def test_conflicting_aliases_are_rejected(tmp_path):
    path = write_synonyms(tmp_path, aliases={"Oma": "Mutter", "oma": "Vater"})

    with pytest.raises(FamilyTaxonomyError, match="Conflicting"):
        load_family_taxonomy_synonyms(path)


def test_empty_entries_are_rejected(tmp_path):
    path = write_synonyms(tmp_path, metadata_relations={"Oma": ""})

    with pytest.raises(FamilyTaxonomyError, match="non-empty"):
        load_family_taxonomy_synonyms(path)


def test_unknown_section_is_rejected(tmp_path):
    path = write_synonyms(tmp_path, nicknames={"Oma": "Mutter"})

    with pytest.raises(FamilyTaxonomyError, match="nicknames"):
        load_family_taxonomy_synonyms(path)


def test_malformed_json_is_rejected(tmp_path):
    path = tmp_path / "broken.json"
    path.write_text("{not json", encoding="utf-8")

    with pytest.raises(json.JSONDecodeError):
        load_family_taxonomy_synonyms(path)
