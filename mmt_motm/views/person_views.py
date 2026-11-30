from django.db.models import Count, F, Q
from django.http import HttpResponsePermanentRedirect
from django.urls import reverse
from django.utils import translation
from django.views.generic import DetailView, ListView, TemplateView

from ..models import Concept, Extraction, Person
from ..person_identity import deduplicate_people, get_person_representative
from .taxonomy import (
    _build_concept_taxonomy_tree,
    annotate_personae_totals,
    find_personae_root,
)


class PersonListView(ListView):
    model = Person
    template_name = "mmt_motm/person_list.html"
    context_object_name = "persons"

    def get_queryset(self):
        people = (
            Person.objects.select_related("birth_place", "death_place")
            .annotate(interview_count=Count("interviews_received", distinct=True))
            .order_by("family_name", "given_name", "pk")
        )
        return deduplicate_people(people)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        for person in context["persons"]:
            person.top_concepts = list(
                Concept.objects.filter(relates_to_concept__people_mentioned=person)
                .annotate(
                    cnt=Count(
                        "relates_to_concept",
                        filter=Q(relates_to_concept__people_mentioned=person),
                    )
                )
                .order_by("-cnt")[:3]
            )
        return context


class PersonTaxonomyView(TemplateView):
    """The Personae concept branch; each node opens the map filtered to its people."""

    template_name = "mmt_motm/person_taxonomy.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        language_code = translation.get_language() or "en"
        roots, _, _ = _build_concept_taxonomy_tree(language_code)
        personae_root = find_personae_root(roots)
        if personae_root is not None:
            annotate_personae_totals(personae_root)
        context["personae_root"] = personae_root
        return context


class PersonDetailView(DetailView):
    model = Person
    template_name = "mmt_motm/person_detail.html"
    context_object_name = "person"

    def get(self, request, *args, **kwargs):
        self.object = self.get_object()
        representative = get_person_representative(self.object)
        if representative.pk != self.object.pk:
            return HttpResponsePermanentRedirect(
                reverse("person_detail", kwargs={"pk": representative.pk})
            )
        context = self.get_context_data(object=self.object)
        return self.render_to_response(context)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        person = self.object
        context["interviews_as_interviewer"] = person.interviews_conducted.all()
        context["interviews_as_interviewee"] = person.interviews_received.all()

        # Prefer quotes the person gave as an interviewee (highest priority
        # first, i.e. gelb=1 before cyan=2 before ohne=3). Only fall back to
        # quotes that merely mention the person when they authored none.
        priority_order = F("priority").asc(nulls_last=True)
        authored_quotes = list(
            Extraction.objects.filter(interview__interviewee=person)
            .exclude(quote="")
            .order_by(priority_order, "pk")[:3]
        )
        if authored_quotes:
            context["quotes"] = authored_quotes
            context["quotes_are_authored"] = True
        else:
            context["quotes"] = list(
                person.relates_to_person.exclude(quote="").order_by(
                    priority_order, "pk"
                )[:3]
            )
            context["quotes_are_authored"] = False

        context["concepts"] = (
            Concept.objects.filter(relates_to_concept__people_mentioned=person)
            .annotate(
                mention_count=Count(
                    "relates_to_concept",
                    filter=Q(relates_to_concept__people_mentioned=person),
                )
            )
            .order_by("-mention_count")[:20]
        )
        context["events"] = person.events.select_related(
            "timespan", "start_location", "end_location"
        ).order_by("timespan__start")
        lang_counts = (
            Extraction.objects.filter(people_mentioned=person)
            .exclude(language="")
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
