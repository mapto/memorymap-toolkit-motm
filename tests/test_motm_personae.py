from django.test import TestCase
from django.utils.translation import override
from django.urls import reverse

from mmt_motm.models import (
    Concept,
    Person,
)


class PersonaeTaxonomyViewTests(TestCase):
    def test_personae_branch_matches_people_list_one_to_one(self):
        personae = Concept.objects.create()
        for language, label in (("en", "Personae"), ("it", "Persone")):
            personae.set_current_language(language)
            personae.label = label
            personae.save()

        legacy_code = Concept.objects.create(parent=personae)
        legacy_code.set_current_language("en")
        legacy_code.label = "Legacy collective code"
        legacy_code.save()

        family = Concept.objects.create(parent=personae)
        family.set_current_language("en")
        family.label = "Stern"
        family.save()

        person_concept = Concept.objects.create(parent=family)
        person_concept.set_current_language("en")
        person_concept.label = "Stern, Josef"
        person_concept.save()

        johanna_concept = Concept.objects.create(parent=family)
        johanna_concept.set_current_language("en")
        johanna_concept.label = "Kaminka, Johanna"
        johanna_concept.save()

        people = [
            Person.objects.create(
                identifier="PERSONAE-000",
                given_name="Johanna",
                family_name="Kaminka",
            ),
            Person.objects.create(
                identifier="PERSONAE-001",
                given_name="Johanna",
                family_name="Stern",
            ),
            Person.objects.create(
                identifier="PERSONAE-002",
                given_name="Ada",
                family_name="Lovelace",
            ),
            Person.objects.create(
                identifier="PERSONAE-003",
                given_name="Ada",
                family_name="Lovelace",
            ),
        ]

        with override("it"):
            person_list_url = reverse("person_list")
            family_url = reverse("concept_detail", args=[family.pk])
            person_urls = [
                reverse("person_detail", args=[person.pk]) for person in people
            ]
            concept_response = self.client.get(reverse("concept_taxonomy"))
            people_response = self.client.get(person_list_url)

        assert person_list_url == "/it/motm/persons/"
        assert concept_response.status_code == 200
        assert people_response.status_code == 200
        tree_content = concept_response.content.decode()
        assert (
            tree_content.count('class="tree-item taxonomy-person"') == len(people) - 2
        )
        detail_link_count = tree_content.count('class="taxonomy-person-detail-link"')
        assert detail_link_count == 0, (
            f"detail links={detail_link_count}; "
            f"Stern rendered={'Stern, Josef' in tree_content}"
        )
        assert "Legacy collective code" in tree_content
        assert "Stern" in tree_content
        assert "Stern, Josef" in tree_content
        assert "Kaminka, Johanna" in tree_content
        assert f'href="{family_url}"' in tree_content
        assert f'href="{person_list_url}"' in tree_content
        assert tree_content.count(f'href="{person_urls[0]}"') == 1
        assert tree_content.count(f'href="{person_urls[1]}"') == 0
        for person_url in person_urls[2:]:
            assert tree_content.count(f'href="{person_url}"') == 1

        list_content = people_response.content.decode()
        assert list_content.count('class="person-row"') == len(people) - 1

    def test_matched_leaf_links_to_person_not_concept(self):
        personae = Concept.objects.create()
        for language, label in (("en", "Personae"), ("it", "Persone")):
            personae.set_current_language(language)
            personae.label = label
            personae.save()

        family = Concept.objects.create(parent=personae)
        family.set_current_language("en")
        family.label = "Kaminka"
        family.save()

        johanna_concept = Concept.objects.create(parent=family)
        johanna_concept.set_current_language("en")
        johanna_concept.label = "Kaminka, Johanna"
        johanna_concept.save()

        person = Person.objects.create(
            identifier="PERSONAE-020",
            given_name="Johanna",
            family_name="Kaminka",
        )

        with override("it"):
            person_url = reverse("person_detail", args=[person.pk])
            concept_url = reverse("concept_detail", args=[johanna_concept.pk])
            response = self.client.get(reverse("concept_taxonomy"))

        assert response.status_code == 200
        content = response.content.decode()
        assert content.count(f'href="{person_url}"') == 1
        assert f'href="{concept_url}"' not in content
        assert 'class="tree-item taxonomy-person"' not in content
        assert "Kaminka, Johanna" in content

    def test_personae_root_without_matches_lists_all_people(self):
        personae = Concept.objects.create()
        for language, label in (("en", "Personae"), ("it", "Persone")):
            personae.set_current_language(language)
            personae.label = label
            personae.save()

        person = Person.objects.create(
            identifier="PERSONAE-030",
            given_name="Ada",
            family_name="Lovelace",
        )

        with override("it"):
            person_url = reverse("person_detail", args=[person.pk])
            person_list_url = reverse("person_list")
            response = self.client.get(reverse("concept_taxonomy"))

        assert response.status_code == 200
        content = response.content.decode()
        assert content.count('class="tree-item taxonomy-person"') == 1
        assert content.count(f'href="{person_url}"') == 1
        assert f'href="{person_list_url}"' in content
        assert "Lovelace, Ada" in content

    def test_duplicate_key_people_are_not_hidden_behind_one_leaf(self):
        personae = Concept.objects.create()
        for language, label in (("en", "Personae"), ("it", "Persone")):
            personae.set_current_language(language)
            personae.label = label
            personae.save()

        family = Concept.objects.create(parent=personae)
        family.set_current_language("en")
        family.label = "Lovelace"
        family.save()

        ada_concept = Concept.objects.create(parent=family)
        ada_concept.set_current_language("en")
        ada_concept.label = "Lovelace, Ada"
        ada_concept.save()

        people = [
            Person.objects.create(
                identifier="PERSONAE-010",
                given_name="Ada",
                family_name="Lovelace",
            ),
            Person.objects.create(
                identifier="PERSONAE-011",
                given_name="Ada",
                family_name="Lovelace",
            ),
        ]

        with override("it"):
            person_urls = [
                reverse("person_detail", args=[person.pk]) for person in people
            ]
            ada_concept_url = reverse("concept_detail", args=[ada_concept.pk])
            concept_response = self.client.get(reverse("concept_taxonomy"))

        assert concept_response.status_code == 200
        tree_content = concept_response.content.decode()
        # One record fills the single leaf, the other stays on the personae root.
        assert tree_content.count('class="tree-item taxonomy-person"') == 1
        for person_url in person_urls:
            assert tree_content.count(f'href="{person_url}"') == 1
        assert tree_content.count(f'href="{ada_concept_url}"') == 0
