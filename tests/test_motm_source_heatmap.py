from django.test import TestCase

from mmt_motm.models import (
    Concept,
    Extraction,
    Interview,
)
from mmt_motm.views import SourceCategoryHeatmapView


class SourceCategoryHeatmapViewTests(TestCase):
    def setUp(self):
        self.used_root = self.make_concept("Used concept")
        self.unused_root = self.make_concept("Unused concept")
        self.used_child = self.make_concept("Used child", parent=self.used_root)

        # The used concept is mentioned in three interviews
        for number in ("001", "002", "003"):
            interview = Interview.objects.create(archive_id=f"I-{number}")
            extraction = Extraction.objects.create(
                identifier=f"E-{number}",
                interview=interview,
            )
            extraction.concepts.add(self.used_child)

    def make_concept(self, label, parent=None):
        concept = Concept.objects.create(parent=parent)
        concept.set_current_language("en")
        concept.label = label
        concept.save()
        return concept

    def heatmap_concept_pks(self):
        view = SourceCategoryHeatmapView()
        view.object_list = Interview.objects.all()
        context = view.get_context_data()
        return [row["concept"].pk for row in context["grid"]]

    def test_heatmap_excludes_unused_root_concepts(self):
        assert self.heatmap_concept_pks() == [self.used_root.pk]

    def test_heatmap_excludes_concepts_in_fewer_than_three_interviews(self):
        rare_root = self.make_concept("Rare concept")
        rare_child = self.make_concept("Rare child", parent=rare_root)
        for number in ("001", "002"):
            extraction = Extraction.objects.create(
                identifier=f"E-rare-{number}",
                interview=Interview.objects.get(archive_id=f"I-{number}"),
            )
            extraction.concepts.add(rare_child)

        assert self.heatmap_concept_pks() == [self.used_root.pk]

    def test_heatmap_counts_interviews_not_total_mentions(self):
        busy_root = self.make_concept("Busy concept")
        busy_child = self.make_concept("Busy child", parent=busy_root)
        interview = Interview.objects.get(archive_id="I-001")
        for number in range(5):
            extraction = Extraction.objects.create(
                identifier=f"E-busy-{number}",
                interview=interview,
            )
            extraction.concepts.add(busy_child)

        assert self.heatmap_concept_pks() == [self.used_root.pk]
