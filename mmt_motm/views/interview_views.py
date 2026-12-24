from collections import defaultdict

from django.db.models import Count
from django.views.generic import DetailView, ListView

from ..models import Concept, Extraction, Interview


class InterviewListView(ListView):
    model = Interview
    template_name = "mmt_motm/interview_list.html"
    context_object_name = "interviews"
    ordering = ["archive_id"]


class InterviewDetailView(DetailView):
    model = Interview
    template_name = "mmt_motm/interview_detail.html"
    context_object_name = "interview"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        interview = self.object
        lang_counts = (
            interview.extracted_from.exclude(language="")
            .values("language")
            .annotate(count=Count("id"))
            .order_by("-count")
        )
        context["language_summary"] = [
            {
                "code": lc["language"],
                "label": Extraction(language=lc["language"]).language_label,
                "count": lc["count"],
            }
            for lc in lang_counts
        ]
        return context


def _lineage(cid, parent_map):
    """Yield a concept id followed by each of its ancestors."""
    visited = set()
    while cid is not None and cid not in visited:
        visited.add(cid)
        yield cid
        cid = parent_map.get(cid)


def _descendants(cid, children_map):
    """Return all descendant ids of ``cid``, flattened across depths."""
    result = []
    stack = list(children_map[cid])
    while stack:
        node = stack.pop()
        result.append(node)
        stack.extend(children_map[node])
    return result


class SourceCategoryHeatmapView(ListView):
    """Sources × concepts heatmap.

    Top level: one row per root concept that has children, aggregated over its
    whole subtree. With ``?concept=<pk>``, rows are the flattened descendants of
    that concept instead, each aggregated over its own subtree.
    """

    model = Interview
    template_name = "mmt_motm/source_category_heatmap.html"
    context_object_name = "interviews"
    # Only concepts mentioned in at least this many interviews get a row
    min_interviews = 3

    def get_selected_concept(self):
        try:
            selected_id = int(self.request.GET.get("concept", ""))
        except (TypeError, ValueError):
            return None
        return Concept.objects.filter(pk=selected_id).first()

    def count_mentions(self, parent_map):
        """Count mentions per (interview_id, concept_id), including every ancestor
        of each tagged concept, so each node holds its subtree total."""
        extractions = Extraction.objects.filter(interview__isnull=False).values_list(
            "interview_id", "concepts__id"
        )
        counts = defaultdict(int)
        for interview_id, concept_id in extractions:
            if concept_id is None:
                continue
            for node_id in _lineage(concept_id, parent_map):
                counts[(interview_id, node_id)] += 1
        return counts

    def build_grid(self, concepts, interviews, counts):
        """One row per concept, one cell per interview; blank rows are skipped."""
        grid = []
        for concept in concepts:
            cells = [counts.get((iv.id, concept.id), 0) for iv in interviews]
            row_total = sum(cells)
            interview_hits = sum(1 for count in cells if count)
            # Skip blank rows and concepts mentioned in fewer than min_interviews
            if not row_total or interview_hits < self.min_interviews:
                continue
            grid.append({"concept": concept, "cells": cells, "total": row_total})
        # Sort by total count, most frequent first
        grid.sort(key=lambda row: row["total"], reverse=True)
        return grid

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        interviews = Interview.objects.select_related("interviewee").order_by(
            "interviewee__family_name", "interviewee__given_name", "archive_id"
        )

        all_concepts = list(Concept.objects.values("id", "parent_id"))
        parent_map = {c["id"]: c["parent_id"] for c in all_concepts}
        children_map = defaultdict(list)
        for c in all_concepts:
            if c["parent_id"] is not None:
                children_map[c["parent_id"]].append(c["id"])

        selected = self.get_selected_concept()
        if selected is not None:
            scope_ids = _descendants(selected.pk, children_map)
        else:
            # Top-level concepts that have children
            scope_ids = [
                cid
                for cid, pid in parent_map.items()
                if pid is None and children_map[cid]
            ]

        counts = self.count_mentions(parent_map)
        concepts = Concept.objects.filter(id__in=scope_ids).order_by(
            "translations__label"
        )
        grid = self.build_grid(concepts, interviews, counts)

        context["concepts"] = concepts
        context["interviews"] = interviews
        context["grid"] = grid
        context["max_count"] = max(
            (count for row in grid for count in row["cells"]), default=1
        )
        context["selected_concept"] = selected
        return context
