from django.test import TestCase
from django.urls import reverse
from django.utils.translation import override

from mmt_motm.models import Concept, Event, Extraction, LocationPoint, Person


def _concept_labelled(label):
    concept = Concept.objects.create()
    concept.set_current_language("en")
    concept.label = label
    concept.save()
    return concept


class LocationDetailViewTests(TestCase):
    def test_berlin_location_lists_citation_tagged_with_same_label_concept(self):
        quote = "Danach war ich noch bei meinen Verwandten in Berlin"
        location_concept = _concept_labelled("Berlin")
        location = LocationPoint.objects.create(
            current_name="Berlin", concept=location_concept
        )
        thematic_concept = _concept_labelled("Berlin")
        extraction = Extraction.objects.create(quote=quote)
        extraction.concepts.add(thematic_concept)

        with override("en"):
            response = self.client.get(reverse("location_detail", args=[location.pk]))
            concept_response = self.client.get(
                reverse("concept_detail", args=[thematic_concept.pk])
            )

        assert response.status_code == 200
        assert quote in response.content.decode()
        assert concept_response.status_code == 302
        assert concept_response.url == reverse("location_detail", args=[location.pk])

    def test_events_table_lists_person_between_date_and_place(self):
        location = LocationPoint.objects.create(current_name="Event location")
        person = Person.objects.create(given_name="Ada", family_name="Lovelace")
        event = Event.objects.create(start_location=location)
        event.persons.add(person)

        with override("en"):
            response = self.client.get(reverse("location_detail", args=[location.pk]))
            person_url = reverse("person_detail", args=[person.pk])

        assert response.status_code == 200
        content = response.content.decode()
        assert content.index("<th>Date</th>") < content.index("<th>Person</th>")
        assert content.index("<th>Person</th>") < content.index("<th>Place</th>")
        assert f'href="{person_url}">Ada Lovelace</a>' in content


class LocationListViewTests(TestCase):
    def test_word_cloud_shows_only_places_with_at_least_two_events(self):
        LocationPoint.objects.create(current_name="Unused place")
        single = LocationPoint.objects.create(current_name="Single event place")
        repeated = LocationPoint.objects.create(current_name="Repeated event place")
        Event.objects.create(start_location=single)
        Event.objects.create(start_location=repeated)
        Event.objects.create(end_location=repeated)

        with override("en"):
            response = self.client.get(reverse("location_list"))

        assert response.status_code == 200
        assert [location.pk for location in response.context["locations"]] == [
            repeated.pk
        ]
