from datetime import date

from django.test import TestCase
from django.utils.translation import override

from mmt_motm.models import (
    Concept,
    Person,
    Timespan,
)
from memorymap_toolkit.catalogs import localized_concept_label, localized_date_label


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


class TimespanLabelLocalizationTests(TestCase):
    def test_label_is_translated_word_by_word(self):
        timespan = Timespan.objects.create(
            label="Anfang Oktober 1938- Mitte Oktober 1938"
        )

        with override("en"):
            assert str(timespan) == "Early October 1938- mid October 1938"
        with override("it"):
            assert str(timespan) == "Inizio ottobre 1938- metà ottobre 1938"
        with override("de"):
            assert str(timespan) == "Anfang Oktober 1938- Mitte Oktober 1938"

    def test_numbers_and_unknown_words_are_kept(self):
        assert localized_date_label("ab 12.04.1932", "en") == "from 12.04.1932"
        assert localized_date_label("1920\nbis 1933?", "en") == "1920 until 1933?"
        assert localized_date_label("12. Apr. 2011", "it") == "12. apr. 2011"
        assert localized_date_label("Quelle 1933", "en") == "Quelle 1933"

    def test_ordinal_noun_is_reordered_per_language(self):
        assert localized_date_label("1. Weltkrieg", "de") == "1. Weltkrieg"
        assert localized_date_label("1. Weltkrieg", "en") == "World War I"
        assert localized_date_label("1. Weltkrieg", "it") == "Prima guerra mondiale"
        assert localized_date_label("2. Weltkrieg", "en") == "World War II"
        assert localized_date_label("3. Weltkrieg", "en") == "World War 3."

    def test_day_before_month_is_not_reordered(self):
        assert localized_date_label("28. Dezember 1938", "en") == "28. December 1938"
        assert localized_date_label("9-10.November 1938", "it") == "9-10.novembre 1938"

    def test_named_period_is_shown_with_its_label(self):
        timespan = Timespan.objects.create(
            start=date(1914, 7, 28),
            end=date(1918, 11, 11),
            certainty="estimated",
            label="1. Weltkrieg",
        )

        with override("en"):
            assert str(timespan) == "World War I"
        with override("de"):
            assert str(timespan) == "1. Weltkrieg"

    def test_empty_label_falls_back_to_dates(self):
        timespan = Timespan.objects.create(
            start=date(1933, 1, 1), end=date(1933, 1, 1)
        )

        with override("en"):
            assert str(timespan) == "1 Jan. 1933"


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
