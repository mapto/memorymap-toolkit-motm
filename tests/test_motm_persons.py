from django.test import TestCase
from django.utils.translation import override
from django.urls import reverse

from mmt_motm.models import (
    Concept,
    Event,
    Extraction,
    LocationPoint,
    Person,
)


class PersonListLocationLinkTests(TestCase):
    def test_present_places_link_to_location_detail(self):
        birth_place = LocationPoint.objects.create(current_name="Frankfurt am Main")
        death_place = LocationPoint.objects.create(current_name="Theresienstadt")
        Person.objects.create(
            given_name="Johanna",
            family_name="Kaminka",
            birth_place=birth_place,
            death_place=death_place,
        )

        with override("en"):
            response = self.client.get(reverse("person_list"))
            birth_url = reverse("location_detail", args=[birth_place.pk])
            death_url = reverse("location_detail", args=[death_place.pk])

        assert response.status_code == 200
        content = response.content.decode()
        assert f'<a href="{birth_url}">Frankfurt am Main</a>' in content
        assert f'<a href="{death_url}">Theresienstadt</a>' in content

    def test_absent_death_place_is_not_linked(self):
        birth_place = LocationPoint.objects.create(current_name="Frankfurt am Main")
        Person.objects.create(
            given_name="Ada",
            family_name="Lovelace",
            birth_place=birth_place,
        )

        with override("en"):
            response = self.client.get(reverse("person_list"))
            birth_url = reverse("location_detail", args=[birth_place.pk])
            location_list_url = reverse("location_list")

        assert response.status_code == 200
        row = (
            response.content.decode()
            .split('class="person-row"', 1)[1]
            .split("</tr>", 1)[0]
        )
        assert row.count(f'href="{birth_url}"') == 1
        assert row.count(f'href="{location_list_url}') == 1


class PersonDetailAliasRedirectTests(TestCase):
    def test_alias_detail_url_redirects_to_the_canonical_person(self):
        canonical = Person.objects.create(
            given_name="Johanna",
            family_name="Kaminka",
        )
        alias = Person.objects.create(
            given_name="Johanna",
            family_name="Stern",
        )

        with override("it"):
            response = self.client.get(reverse("person_detail", args=[alias.pk]))
            canonical_url = reverse("person_detail", args=[canonical.pk])

        assert response.status_code == 301
        assert response["Location"] == canonical_url


class PersonAliasVisualizationTests(TestCase):
    def setUp(self):
        self.canonical = Person.objects.create(
            given_name="Johanna",
            family_name="Kaminka",
            previous_family_name="Stern",
        )
        self.alias = Person.objects.create(
            given_name="Johanna",
            family_name="Stern",
        )

    def test_person_search_returns_one_reviewed_identity(self):
        response = self.client.get(reverse("person_search"), {"q": "Johanna"})

        assert response.status_code == 200
        assert response.json() == [
            {"id": self.canonical.pk, "name": "Kaminka, Johanna"},
        ]

    def test_previous_surname_search_returns_the_canonical_person(self):
        response = self.client.get(reverse("person_search"), {"q": "Stern"})

        assert response.status_code == 200
        assert response.json() == [
            {"id": self.canonical.pk, "name": "Kaminka, Johanna"},
        ]

    def test_global_search_returns_one_reviewed_identity(self):
        response = self.client.get(reverse("global_search"), {"q": "Johanna"})

        assert response.status_code == 200
        assert [person["id"] for person in response.json()["people"]] == [
            self.canonical.pk,
        ]

    def test_event_detail_renders_an_alias_identity_once(self):
        event = Event.objects.create()
        event.persons.add(self.canonical, self.alias)

        response = self.client.get(reverse("event_detail", args=[event.pk]))

        assert response.status_code == 200
        content = response.content.decode()
        canonical_url = reverse("person_detail", args=[self.canonical.pk])
        alias_url = reverse("person_detail", args=[self.alias.pk])
        assert content.count(f'href="{canonical_url}"') == 1
        assert f'href="{alias_url}"' not in content

    def test_location_detail_deduplicates_people_and_event_participants(self):
        location = LocationPoint.objects.create(current_name="Alias test location")
        self.canonical.birth_place = location
        self.canonical.save()
        self.alias.birth_place = location
        self.alias.save()
        event = Event.objects.create(start_location=location)
        event.persons.add(self.canonical, self.alias)

        response = self.client.get(reverse("location_detail", args=[location.pk]))

        assert response.status_code == 200
        content = response.content.decode()
        canonical_url = reverse("person_detail", args=[self.canonical.pk])
        alias_url = reverse("person_detail", args=[self.alias.pk])
        assert content.count(f'href="{canonical_url}"') == 2
        assert f'href="{alias_url}"' not in content

    def test_concept_detail_people_collection_deduplicates_aliases(self):
        concept = Concept.objects.create()
        concept.set_current_language("en")
        concept.label = "Alias mention concept"
        concept.save()
        for person, identifier in (
            (self.canonical, "ALIAS-MENTION-CANONICAL"),
            (self.alias, "ALIAS-MENTION-VARIANT"),
        ):
            extraction = Extraction.objects.create(
                identifier=identifier,
                people_mentioned=person,
            )
            extraction.concepts.add(concept)

        response = self.client.get(reverse("concept_detail", args=[concept.pk]))

        assert response.status_code == 200
        assert [person.pk for person in response.context["persons"]] == [
            self.canonical.pk,
        ]

    def test_personae_taxonomy_and_concept_detail_open_canonical_person(self):
        personae = Concept.objects.create()
        for language, label in (("en", "Personae"), ("it", "Persone")):
            personae.set_current_language(language)
            personae.label = label
            personae.save()
        family = Concept.objects.create(parent=personae)
        family.set_current_language("en")
        family.label = "Stern"
        family.save()
        person_concept = Concept.objects.create(parent=family)
        person_concept.set_current_language("en")
        person_concept.label = "Kaminka, Johanna"
        person_concept.save()
        other_root = Concept.objects.create()
        other_root.set_current_language("en")
        other_root.label = "Kultureme"
        other_root.save()
        other_concept = Concept.objects.create(parent=other_root)
        other_concept.set_current_language("en")
        other_concept.label = "Kaminka, Johanna"
        other_concept.save()

        with override("it"):
            taxonomy_response = self.client.get(reverse("concept_taxonomy"))
            person_concept_response = self.client.get(
                reverse("concept_detail", args=[person_concept.pk])
            )
            other_concept_response = self.client.get(
                reverse("concept_detail", args=[other_concept.pk])
            )
            person_url = reverse("person_detail", args=[self.canonical.pk])

        assert taxonomy_response.status_code == 200
        tree_content = taxonomy_response.content.decode()
        assert tree_content.count(f'href="{person_url}"') == 1
        assert (
            f'href="{reverse("concept_detail", args=[person_concept.pk])}"'
            not in tree_content
        )
        assert person_concept_response.status_code == 302
        assert person_concept_response["Location"] == person_url
        assert other_concept_response.status_code == 200
