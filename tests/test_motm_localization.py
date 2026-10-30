from django.test import TestCase
from django.utils.translation import override

from mmt_motm.models import (
    Concept,
    Person,
)
from memorymap_toolkit.catalogs import localized_concept_label


class PersonDescriptionLocalizationTests(TestCase):
    def test_prosecuted_group_is_localized(self):
        person = Person.objects.create(
            given_name="Test",
            family_name="Person",
        )
        person.set_current_language("en")
        person.description = "Deutsche Jude und Jüdinnen"
        person.save()

        with override("it"):
            assert person.localized_description == "Ebrei tedeschi"

        with override("de"):
            assert person.localized_description == "Deutsche Jude und Jüdinnen"

    def test_person_metadata_values_are_localized(self):
        person = Person.objects.create(
            given_name="Test",
            family_name="Person",
            education="Realgymnasium Gießen (kein Abschluss, Zwangsabgang 1935); Hachschara (Schlesien) 1935; Jeschiwa Frankfurt 1936",
            occupation_at_emigration="Schüler",
            occupation_at_source="Bibliothekar, Universitätsbibliothek Haifa (em., 1966–1986)",
            residence_at_source="Haifa",
        )

        with override("it"):
            assert person.localized_education == (
                "Realgymnasium Gießen (nessun diploma, allontanamento forzato 1935); "
                "Hachshara (Slesia) 1935; yeshiva di Francoforte 1936"
            )
            assert person.localized_occupation_at_emigration == "studente"
            assert person.localized_occupation_at_source == (
                "Bibliotecario, Biblioteca dell'Università di Haifa (emerito, 1966–1986)"
            )
            assert person.residence_at_source == "Haifa"


class ConceptLabelLocalizationTests(TestCase):
    def test_localized_label_uses_parler_translation_table(self):
        concept = Concept.objects.create()
        for language, label in (
            ("en", "Parler English"),
            ("de", "Parler German"),
            ("it", "Parler Italian"),
        ):
            concept.set_current_language(language)
            concept.label = label
            concept.save()

        assert localized_concept_label(concept, "de") == "Parler German"
        assert localized_concept_label(concept, "it") == "Parler Italian"
