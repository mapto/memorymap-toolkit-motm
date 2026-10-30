from django.test import TestCase
from django.utils.translation import override
from django.urls import reverse

from mmt_motm.models import (
    Concept,
    Extraction,
)
from mmt_motm.views import ConceptTaxonomyView


class ConceptTaxonomyViewTests(TestCase):
    def test_roots_are_not_repeated_for_each_translation(self):
        concept = Concept.objects.create()
        for language, label in (
            ("en", "English root"),
            ("de", "Deutscher Stamm"),
            ("it", "Radice italiana"),
        ):
            concept.set_current_language(language)
            concept.label = label
            concept.save()

        with override("de"):
            roots = list(ConceptTaxonomyView().get_queryset())

        assert [root.pk for root in roots] == [concept.pk]

    def test_english_taxonomy_root_falls_back_for_german_view(self):
        concept = Concept.objects.create()
        concept.set_current_language("en")
        concept.label = "English-only taxonomy root"
        concept.save()

        with override("de"):
            roots = list(ConceptTaxonomyView().get_queryset())

        assert [root.pk for root in roots] == [concept.pk]
        assert roots[0].label == "English-only taxonomy root"


class ConceptListViewTests(TestCase):
    def make_concept(self, label):
        concept = Concept.objects.create()
        concept.set_current_language("en")
        concept.label = label
        concept.save()
        return concept

    def test_word_cloud_shows_only_concepts_with_at_least_two_quotes(self):
        self.make_concept("Unused concept")
        single = self.make_concept("Single quote concept")
        repeated = self.make_concept("Repeated quote concept")
        Extraction.objects.create(identifier="E-single-001").concepts.add(single)
        for number in ("001", "002"):
            Extraction.objects.create(identifier=f"E-repeated-{number}").concepts.add(
                repeated
            )

        with override("en"):
            response = self.client.get(reverse("concept_list"))

        assert response.status_code == 200
        assert [concept.pk for concept in response.context["concepts"]] == [repeated.pk]
