from collections import Counter, defaultdict
from itertools import combinations

from django.db.models import Count
from django.shortcuts import redirect
from django.urls import reverse
from django.utils import translation
from django.views.generic import DetailView, ListView, TemplateView

from ..models import Concept, Extraction, Person
from ..person_identity import deduplicate_people
from .taxonomy import (
    _build_concept_taxonomy_tree,
    _location_point_for_concept,
    _person_for_concept,
)


def _top_level_id(cid, parent_map):
    """Return the id of the root concept above ``cid``."""
    visited = set()
    while parent_map.get(cid) is not None and cid not in visited:
        visited.add(cid)
        cid = parent_map[cid]
    return cid


def concept_correlations(min_weight):
    """Build the co-occurrence graph of concepts tagged on the same extraction.

    Returns ``(nodes, links)``. Each link weight is the number of extractions
    that carry both concepts; links below ``min_weight`` are dropped, and only
    concepts that keep at least one link become nodes.
    """
    parent_map = dict(Concept.objects.values_list("id", "parent_id"))

    extraction_concepts = _extraction_concept_map()

    pair_counts = Counter()
    mention_counts = Counter()
    for concept_ids in extraction_concepts.values():
        mention_counts.update(concept_ids)
        pair_counts.update(combinations(sorted(concept_ids), 2))

    links = [
        {"source": a, "target": b, "weight": weight}
        for (a, b), weight in pair_counts.items()
        if weight >= min_weight
    ]
    node_ids = {link["source"] for link in links} | {link["target"] for link in links}
    labels = {
        concept.pk: concept.label
        for concept in Concept.objects.filter(pk__in=node_ids)
    }
    nodes = [
        {
            "id": cid,
            "label": labels[cid],
            "url": reverse("concept_detail", args=[cid]),
            "group": _top_level_id(cid, parent_map),
            "mentions": mention_counts[cid],
        }
        for cid in sorted(node_ids)
    ]
    return nodes, links


def _extraction_concept_map():
    """Map each extraction id to the set of concept ids assigned to it."""
    extraction_concepts = defaultdict(set)
    for extraction_id, concept_id in Extraction.objects.filter(
        concepts__isnull=False
    ).values_list("id", "concepts__id"):
        extraction_concepts[extraction_id].add(concept_id)
    return extraction_concepts


def concept_correlation_groups():
    """Group concepts by the citations they are assigned to together.

    Each distinct set of two or more concepts found on a citation is one group;
    ``citations`` counts how many citations carry exactly that set. Groups are
    sorted by number of concepts, then citation count, then first label.
    """
    set_counts = Counter(
        frozenset(concept_ids)
        for concept_ids in _extraction_concept_map().values()
        if len(concept_ids) >= 2
    )
    labels = {
        concept.pk: concept.label
        for concept in Concept.objects.filter(
            pk__in={cid for concept_set in set_counts for cid in concept_set}
        )
    }
    groups = []
    for concept_set, citations in set_counts.items():
        concepts = sorted(
            (
                {
                    "id": cid,
                    "label": labels[cid],
                    "url": reverse("concept_detail", args=[cid]),
                }
                for cid in concept_set
            ),
            key=lambda concept: concept["label"],
        )
        groups.append({"concepts": concepts, "citations": citations})
    groups.sort(
        key=lambda group: (
            -len(group["concepts"]),
            -group["citations"],
            group["concepts"][0]["label"],
        )
    )
    return groups


class ConceptCorrelationView(TemplateView):
    """Force-directed graph of concepts that are tagged on the same extractions."""

    template_name = "mmt_motm/concept_correlations.html"
    default_min_weight = 2

    def get_min_weight(self):
        try:
            return max(1, int(self.request.GET.get("min", self.default_min_weight)))
        except (TypeError, ValueError):
            return self.default_min_weight

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        min_weight = self.get_min_weight()
        nodes, links = concept_correlations(min_weight)
        context.update(
            {
                "min_weight": min_weight,
                "graph": {"nodes": nodes, "links": links},
                "node_count": len(nodes),
                "link_count": len(links),
            }
        )
        return context


class ConceptCorrelationGroupsView(TemplateView):
    """Table of concept sets assigned together on citations, largest first."""

    template_name = "mmt_motm/concept_correlation_groups.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["groups"] = concept_correlation_groups()
        return context


class ConceptListView(ListView):
    model = Concept
    template_name = "mmt_motm/concept_list.html"
    context_object_name = "concepts"

    def get_queryset(self):
        # Word cloud: only concepts linked to at least two quotes
        return (
            Concept.objects.annotate(quote_count=Count("relates_to_concept"))
            .filter(quote_count__gte=2)
            .order_by("-quote_count")
        )


class ConceptDetailView(DetailView):
    model = Concept
    template_name = "mmt_motm/concept_detail.html"
    context_object_name = "concept"

    def get(self, request, *args, **kwargs):
        self.object = self.get_object()
        person = _person_for_concept(self.object)
        if person:
            return redirect("person_detail", pk=person.pk)
        location = _location_point_for_concept(self.object)
        if location:
            return redirect("location_detail", pk=location.pk)
        context = self.get_context_data(object=self.object)
        return self.render_to_response(context)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        concept = self.object
        quotes = concept.relates_to_concept.exclude(quote="")
        context["quotes"] = quotes.prefetch_related("concepts")
        context["persons"] = deduplicate_people(
            Person.objects.filter(relates_to_person__concepts=concept)
            .distinct()
            .order_by("family_name", "given_name", "pk")
        )
        # Build ancestor breadcrumb (excluding self)
        breadcrumb_items = []
        node = concept.parent
        while node:
            breadcrumb_items.append(
                {
                    "label": node.label,
                    "url": reverse("concept_detail", args=[node.pk]),
                    "icon": node.icon or None,
                }
            )
            node = node.parent
        breadcrumb_items.reverse()
        context["breadcrumb_items"] = breadcrumb_items
        return context


class ConceptTaxonomyView(ListView):
    model = Concept
    template_name = "mmt_motm/concept_taxonomy.html"
    context_object_name = "roots"

    def get_queryset(self):
        language_code = translation.get_language() or "en"
        roots, _, _ = _build_concept_taxonomy_tree(language_code)
        return roots
