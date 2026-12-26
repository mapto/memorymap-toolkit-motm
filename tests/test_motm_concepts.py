from django.test import TestCase
from django.utils.translation import override
from django.urls import reverse

from mmt_motm.models import (
    Concept,
    Extraction,
)
from mmt_motm.views import ConceptTaxonomyView
from mmt_motm.views.concept_views import concept_correlation_groups, concept_correlations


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


class ConceptCorrelationTests(TestCase):
    def setUp(self):
        self.root = self.make_concept("Correlation root")
        self.alpha = self.make_concept("Alpha", parent=self.root)
        self.beta = self.make_concept("Beta", parent=self.root)
        self.gamma = self.make_concept("Gamma")

        # Alpha and Beta share three extractions; Gamma shares one with Alpha
        for concepts in (
            [self.alpha, self.beta],
            [self.alpha, self.beta],
            [self.alpha, self.beta, self.gamma],
            [self.alpha, self.gamma],
        ):
            extraction = Extraction.objects.create()
            extraction.concepts.set(concepts)

    def make_concept(self, label, parent=None):
        concept = Concept.objects.create(parent=parent)
        concept.set_current_language("en")
        concept.label = label
        concept.save()
        return concept

    def test_links_count_shared_extractions(self):
        nodes, links = concept_correlations(min_weight=1)

        weights = {
            frozenset((link["source"], link["target"])): link["weight"]
            for link in links
        }
        assert weights[frozenset((self.alpha.pk, self.beta.pk))] == 3
        assert weights[frozenset((self.alpha.pk, self.gamma.pk))] == 2
        assert weights[frozenset((self.beta.pk, self.gamma.pk))] == 1

    def test_min_weight_drops_weak_links_and_orphan_nodes(self):
        nodes, links = concept_correlations(min_weight=3)

        assert [(link["source"], link["target"]) for link in links] == [
            (min(self.alpha.pk, self.beta.pk), max(self.alpha.pk, self.beta.pk))
        ]
        assert {node["label"] for node in nodes} == {"Alpha", "Beta"}

    def test_nodes_are_grouped_by_top_level_concept(self):
        nodes, _ = concept_correlations(min_weight=1)
        groups = {node["label"]: node["group"] for node in nodes}

        assert groups["Alpha"] == self.root.pk
        assert groups["Beta"] == self.root.pk
        assert groups["Gamma"] == self.gamma.pk

    def test_invalid_min_parameter_falls_back_to_default(self):
        response = self.client.get(reverse("concept_correlations"), {"min": "abc"})

        assert response.status_code == 200
        assert response.context["min_weight"] == 2

    def test_groups_are_citation_concept_sets_largest_first(self):
        groups = concept_correlation_groups()

        assert [
            ([concept["label"] for concept in group["concepts"]], group["citations"])
            for group in groups
        ] == [
            (["Alpha", "Beta", "Gamma"], 1),
            (["Alpha", "Beta"], 2),
            (["Alpha", "Gamma"], 1),
        ]

    def test_concepts_without_a_shared_citation_are_not_grouped(self):
        delta = self.make_concept("Delta")
        epsilon = self.make_concept("Epsilon")
        Extraction.objects.create().concepts.set([delta, epsilon])

        groups = concept_correlation_groups()
        group_sets = [
            {concept["label"] for concept in group["concepts"]} for group in groups
        ]

        assert {"Delta", "Epsilon"} in group_sets
        assert not any({"Alpha", "Delta"} <= group_set for group_set in group_sets)

    def test_groups_page_lists_groups_from_context(self):
        response = self.client.get(reverse("concept_correlation_groups"))

        assert response.status_code == 200
        assert [len(group["concepts"]) for group in response.context["groups"]] == [
            3,
            2,
            2,
        ]
