import json
import re

from django.contrib.gis.geos import Point
from django.test import TestCase
from django.urls import reverse
from django.utils.translation import override

from mmt_motm.models import Concept, Event, LocationPoint, Person


SELECTION_RE = re.compile(
    r'<script id="initial-map-selection" type="application/json">(.*?)</script>',
    re.DOTALL,
)


def _concept(label, parent=None, languages=("en",)):
    concept = Concept.objects.create(parent=parent)
    for language in languages:
        concept.set_current_language(language)
        concept.label = label
        concept.save()
    return concept


def _personae_root():
    return _concept("Personae", languages=("en", "it"))


class PersonTaxonomyTestBase(TestCase):
    def build_tree(self):
        """Personae > Kaminka > Kaminka, Johanna, plus an empty branch."""
        personae = _personae_root()
        family = _concept("Kaminka", parent=personae)
        johanna_concept = _concept("Kaminka, Johanna", parent=family)
        empty_branch = _concept("Empty branch", parent=personae)
        person = Person.objects.create(
            identifier="PERSONAE-TAX-001",
            given_name="Johanna",
            family_name="Kaminka",
        )
        return personae, family, johanna_concept, empty_branch, person

    def mapped_event(self, person):
        start = LocationPoint.objects.create(
            current_name="Start", location=Point(12.0, 48.0)
        )
        end = LocationPoint.objects.create(
            current_name="End", location=Point(12.5, 48.5)
        )
        event = Event.objects.create(start_location=start, end_location=end)
        event.set_current_language("en")
        event.description = "Test event"
        event.save()
        event.persons.add(person)
        return event, start, end


class PersonTaxonomyPageTests(PersonTaxonomyTestBase):
    def test_navbar_offers_individuals_and_taxonomy(self):
        with override("en"):
            list_url = reverse("person_list")
            taxonomy_url = reverse("person_taxonomy")
            response = self.client.get(list_url)

        assert taxonomy_url == "/en/motm/persons/taxonomy/"
        content = response.content.decode()
        assert 'id="personsDropdown"' in content
        assert f'href="{list_url}">Individuals</a>' in content
        assert f'href="{taxonomy_url}">Taxonomy</a>' in content

    def test_taxonomy_nodes_link_to_filtered_map(self):
        personae, family, johanna_concept, empty_branch, person = self.build_tree()

        with override("en"):
            response = self.client.get(reverse("person_taxonomy"))
            index_url = reverse("index")

        assert response.status_code == 200
        content = response.content.decode()
        assert f'href="{index_url}?personae={personae.pk}"' in content
        assert f'href="{index_url}?personae={family.pk}"' in content
        assert f'href="{index_url}?personae={johanna_concept.pk}"' in content
        assert f'?personae={empty_branch.pk}"' not in content

    def test_people_link_to_person_detail(self):
        _, _, _, _, person = self.build_tree()

        with override("en"):
            response = self.client.get(reverse("person_taxonomy"))
            person_url = reverse("person_detail", args=[person.pk])

        assert response.status_code == 200
        assert response.content.decode().count(f'href="{person_url}"') == 1

    def test_taxonomy_page_renders_without_personae_root(self):
        with override("en"):
            response = self.client.get(reverse("person_taxonomy"))

        assert response.status_code == 200
        assert "Person Taxonomy" in response.content.decode()


class MapSelectionForPersonaeNodeTests(PersonTaxonomyTestBase):
    def test_index_selects_events_and_locations_of_node_subtree(self):
        _, family, _, _, person = self.build_tree()
        event, start, end = self.mapped_event(person)

        with override("en"):
            response = self.client.get(reverse("index"), {"personae": family.pk})

        assert response.status_code == 200
        match = SELECTION_RE.search(response.content.decode())
        assert match is not None
        selection = json.loads(match.group(1))
        assert selection["type"] == "taxonomy"
        assert selection["id"] == family.pk
        assert selection["event_ids"] == [event.pk]
        assert selection["location_ids"] == sorted([start.pk, end.pk])

    def test_index_without_known_personae_node_has_no_selection(self):
        self.build_tree()

        with override("en"):
            unknown = self.client.get(reverse("index"), {"personae": 999999})
            invalid = self.client.get(reverse("index"), {"personae": "abc"})
            plain = self.client.get(reverse("index"))

        for response in (unknown, invalid, plain):
            assert response.status_code == 200
            assert '<script id="initial-map-selection"' not in response.content.decode()
