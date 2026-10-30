from datetime import date

from django.test import TestCase
from django.utils.translation import override
from django.urls import reverse

from mmt_motm.models import (
    Event,
    LocationPoint,
    Person,
    Timespan,
)


class EventListViewTests(TestCase):
    def test_timeline_lists_person_between_date_and_place(self):
        location = LocationPoint.objects.create(current_name="Timeline location")
        person = Person.objects.create(given_name="Ada", family_name="Lovelace")
        event = Event.objects.create(start_location=location)
        event.persons.add(person)

        with override("en"):
            response = self.client.get(reverse("event_list"))
            person_url = reverse("person_detail", args=[person.pk])

        assert response.status_code == 200
        content = response.content.decode()
        assert content.index('data-col="0">Date') < content.index('data-col="1">Person')
        assert content.index('data-col="1">Person') < content.index(
            'data-col="2">Place'
        )
        assert f'href="{person_url}">Ada Lovelace</a>' in content

    def test_timeline_orders_events_by_start_then_end_date(self):
        long_1950s = Event.objects.create(
            timespan=Timespan.objects.create(  # ty: ignore[unresolved-attribute]  # Django dynamic manager
                start=date(1950, 1, 1), end=date(1960, 1, 1)
            )
        )
        short_1950s = Event.objects.create(
            timespan=Timespan.objects.create(  # ty: ignore[unresolved-attribute]  # Django dynamic manager
                start=date(1950, 1, 1), end=date(1955, 1, 1)
            )
        )
        early = Event.objects.create(
            timespan=Timespan.objects.create(  # ty: ignore[unresolved-attribute]  # Django dynamic manager
                start=date(1940, 1, 1), end=date(1945, 1, 1)
            )
        )

        with override("en"):
            response = self.client.get(reverse("event_list"))

        assert response.status_code == 200
        assert [event.pk for event in response.context["events"]] == [
            early.pk,
            short_1950s.pk,
            long_1950s.pk,
        ]
