from django.test import TestCase
from django.contrib.gis.geos import Point

from mmt_motm.models import (
    Event,
    LocationPoint,
    Person,
)


class GlobalSearchTests(TestCase):
    def test_search_returns_localized_categories_and_map_metadata(self):
        person = Person.objects.create(given_name="Ada", family_name="Test")
        start = LocationPoint.objects.create(
            current_name="Start", location=Point(8.0, 50.0)
        )
        end = LocationPoint.objects.create(
            current_name="End", location=Point(9.0, 51.0)
        )
        event = Event.objects.create(start_location=start, end_location=end)
        event.set_current_language("en")
        event.description = "Journey test"
        event.save()
        event.persons.add(person)

        response = self.client.get("/en/motm/search/?q=Ada")

        assert response.status_code == 200
        person_result = response.json()["people"][0]
        assert person_result["event_ids"] == [event.pk]
        assert person_result["location_ids"] == [start.pk, end.pk]

        response = self.client.get("/en/motm/search/?q=Journey")
        event_result = response.json()["events"][0]
        assert event_result["id"] == event.pk
        assert event_result["location_ids"] == [start.pk, end.pk]
