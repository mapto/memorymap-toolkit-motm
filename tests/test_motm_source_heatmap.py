from django.test import RequestFactory, TestCase

from mmt_motm.models import Concept, Extraction, Interview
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

    def heatmap_context(self, query=""):
        view = SourceCategoryHeatmapView()
        view.setup(RequestFactory().get("/", {"concept": query} if query else {}))
        view.object_list = Interview.objects.all()
        return view.get_context_data()

    def heatmap_concept_pks(self, query=""):
        return [row["concept"].pk for row in self.heatmap_context(query)["grid"]]

    def test_heatmap_excludes_unused_root_concepts(self):
        assert self.heatmap_concept_pks() == [self.used_root.pk]

    def test_heatmap_excludes_roots_without_children(self):
        childless_root = self.make_concept("Childless concept")
        for number in ("001", "002", "003"):
            extraction = Extraction.objects.create(
                identifier=f"E-childless-{number}",
                interview=Interview.objects.get(archive_id=f"I-{number}"),
            )
            extraction.concepts.add(childless_root)

        assert self.heatmap_concept_pks() == [self.used_root.pk]

    def test_drilldown_lists_flattened_descendants_without_selected_concept(self):
        grandchild = self.make_concept("Grandchild", parent=self.used_child)
        extraction = Extraction.objects.create(
            identifier="E-grandchild",
            interview=Interview.objects.get(archive_id="I-001"),
        )
        extraction.concepts.add(grandchild)
        for number in ("002", "003"):
            extraction = Extraction.objects.create(
                identifier=f"E-grandchild-{number}",
                interview=Interview.objects.get(archive_id=f"I-{number}"),
            )
            extraction.concepts.add(grandchild)

        pks = self.heatmap_concept_pks(query=str(self.used_root.pk))

        # Selected concept excluded; descendants flattened; rows aggregate subtree
        assert pks == [self.used_child.pk, grandchild.pk]
        view = self.heatmap_context(query=str(self.used_root.pk))["selected_concept"]
        assert view == self.used_root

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
