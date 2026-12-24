from collections import defaultdict

from django.db.models import Count, OuterRef, Q, Subquery
from django.urls import reverse
from django.utils import translation
from django.views.generic import DetailView, ListView

from ..models import Concept, Event, Extraction, LocationPoint
from ..person_identity import deduplicate_people
from .taxonomy import _build_concept_taxonomy_tree, _location_taxonomy_key


def _citation_concept_ids(location):
    """Return ids of concepts whose citations belong to ``location``.

    That is the location's concept subtree (its sublocations) plus any concept
    labelled like the location or like a concept in that subtree, because the
    same place is also tagged as a thematic concept.
    """
    children = defaultdict(set)
    keys_by_id = defaultdict(set)
    for pk, parent_id, label in Concept.objects.values_list(
        "pk", "parent_id", "translations__label"
    ):
        if parent_id is not None:
            children[parent_id].add(pk)
        key = _location_taxonomy_key(label)
        if key:
            keys_by_id[pk].add(key)

    subtree = set()
    frontier = [location.concept_id] if location.concept_id else []
    while frontier:
        node = frontier.pop()
        if node not in subtree:
            subtree.add(node)
            frontier.extend(children[node])

    keys = {_location_taxonomy_key(location.current_name)}
    for pk in subtree:
        keys |= keys_by_id[pk]
    keys.discard("")
    matched = {pk for pk, pk_keys in keys_by_id.items() if pk_keys & keys}
    return subtree | matched


class LocationListView(ListView):
    model = LocationPoint
    template_name = "mmt_motm/location_list.html"
    context_object_name = "locations"

    def get_queryset(self):
        # Subquery: dominant icon from events departing this location
        dominant_icon = (
            Concept.objects.filter(
                events__start_location=OuterRef("pk"),
                icon__gt="",
            )
            .values("icon")
            .annotate(cnt=Count("id"))
            .order_by("-cnt")
            .values("icon")[:1]
        )

        # Word cloud: only places with at least two events
        return (
            LocationPoint.objects.select_related("region")
            .annotate(
                event_count=Count("events_started", distinct=True)
                + Count("events_ended", distinct=True),
                dominant_icon=Subquery(dominant_icon),
            )
            .filter(event_count__gte=2)
            .order_by("-event_count", "current_name")
        )


class LocationMapView(ListView):
    model = LocationPoint
    template_name = "mmt_motm/location_map.html"
    context_object_name = "locations"

    def get_queryset(self):
        dominant_icon = (
            Concept.objects.filter(
                events__start_location=OuterRef("pk"),
                icon__gt="",
            )
            .values("icon")
            .annotate(cnt=Count("id"))
            .order_by("-cnt")
            .values("icon")[:1]
        )

        return (
            LocationPoint.objects.annotate(
                event_count=Count("events_started", distinct=True)
                + Count("events_ended", distinct=True),
                dominant_icon=Subquery(dominant_icon),
            )
            .exclude(location__isnull=True)
            .order_by("current_name")
        )


class LocationDetailView(DetailView):
    model = LocationPoint
    template_name = "mmt_motm/location_detail.html"
    context_object_name = "location"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        loc = self.object
        events = (
            Event.objects.filter(Q(start_location=loc) | Q(end_location=loc))
            .select_related("timespan", "start_location", "end_location")
            .prefetch_related("persons")
            .annotate(
                dominant_icon=Subquery(
                    Concept.objects.filter(events=OuterRef("pk"))
                    .exclude(icon="")
                    .values("icon")
                    .annotate(cnt=Count("id"))
                    .order_by("-cnt")
                    .values("icon")[:1]
                )
            )
            .order_by("timespan__start")
        )
        context["events"] = list(events)
        for event in context["events"]:
            event.display_persons = deduplicate_people(
                event.persons.order_by("family_name", "given_name", "pk")
            )
        context["persons_born_here"] = deduplicate_people(
            loc.people_born_here.order_by("family_name", "given_name", "pk")
        )
        context["persons_died_here"] = deduplicate_people(
            loc.people_died_here.order_by("family_name", "given_name", "pk")
        )

        # Dominant concept icon from departing events
        dominant = (
            Concept.objects.filter(events__start_location=loc, icon__gt="")
            .values("icon")
            .annotate(cnt=Count("id"))
            .order_by("-cnt")
            .first()
        )
        context["dominant_icon"] = dominant["icon"] if dominant else ""

        # Citations (belege rows) tagged with this location's concept subtree
        # or with a concept labelled like the location or its sublocations.
        context["citations"] = (
            Extraction.objects.filter(concepts__in=_citation_concept_ids(loc))
            .select_related("people_mentioned", "interview", "interview__interviewee")
            .prefetch_related("concepts", "interview__urls")
            .distinct()
            .order_by("identifier")
        )

        # Breadcrumb: region hierarchy + concept hierarchy merged
        breadcrumb_items = []
        if loc.region:
            region_chain = []
            node = loc.region
            while node:
                region_chain.append(node)
                node = node.part_of
            region_chain.reverse()
            for region in region_chain:
                breadcrumb_items.append(
                    {"label": region.name, "url": None, "icon": "fa-globe"}
                )
        if loc.concept:
            concept_chain = []
            node = loc.concept.parent
            while node:
                concept_chain.append(node)
                node = node.parent
            concept_chain.reverse()
            for concept in concept_chain:
                breadcrumb_items.append(
                    {
                        "label": concept.label,
                        "url": reverse("concept_detail", args=[concept.pk]),
                        "icon": concept.icon or None,
                    }
                )
        context["breadcrumb_items"] = breadcrumb_items

        return context


class LocationTaxonomyView(ListView):
    model = Concept
    template_name = "mmt_motm/location_taxonomy.html"
    context_object_name = "roots"

    def get_queryset(self):
        language_code = translation.get_language() or "en"
        _, go_root, matched_orphans = _build_concept_taxonomy_tree(language_code)
        self._location_unassigned_ids = matched_orphans
        return go_root.taxonomy_children if go_root else []

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["unassigned"] = (
            LocationPoint.objects.filter(concept__isnull=True)
            .exclude(pk__in=getattr(self, "_location_unassigned_ids", set()))
            .order_by("current_name")
        )
        return context
