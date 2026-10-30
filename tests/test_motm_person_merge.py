import json

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from mmt_motm.models import (
    Event,
    Extraction,
    Interview,
    LocationPoint,
    Person,
    Relationship,
    RelationshipType,
    Timespan,
    URL,
)
from mmt_motm.person_merge import PersonMergeError, merge_person_records


class PersonMergeTests(TestCase):
    def test_api_merge_action_returns_merged_ids(self):
        canonical = Person.objects.create(
            given_name="Johanna",
            family_name="Kaminka",
        )
        duplicate = Person.objects.create(
            given_name="Johanna",
            family_name="Stern",
        )
        user = get_user_model().objects.create_user(username="person-merger")
        self.client.force_login(user)

        response = self.client.post(
            reverse("api-person-merge", args=[canonical.pk]),
            data=json.dumps({"duplicate_ids": [duplicate.pk]}),
            content_type="application/json",
        )

        assert response.status_code == 200, response.content.decode()
        assert response.json() == {
            "canonical_id": canonical.pk,
            "merged_ids": [duplicate.pk],
        }
        assert not Person.objects.filter(pk=duplicate.pk).exists()

    def test_merge_preserves_all_person_relationships(self):
        canonical = Person.objects.create(
            identifier="MERGE-CANONICAL",
            given_name="Johanna",
            family_name="Kaminka",
        )
        duplicate = Person.objects.create(
            given_name="Johanna",
            family_name="Stern",
        )
        relative = Person.objects.create(
            given_name="Josef",
            family_name="Stern",
        )
        lifespan = Timespan.objects.create()  # ty: ignore[unresolved-attribute]  # Django dynamic manager
        birth_place = LocationPoint.objects.create(current_name="Birthplace")
        death_place = LocationPoint.objects.create(current_name="Deathplace")
        duplicate.gender = "female"
        duplicate.education = "Secondary school"
        duplicate.occupation_at_source = "Teacher"
        duplicate.lifespan = lifespan
        duplicate.birth_place = birth_place
        duplicate.death_place = death_place
        duplicate.save()
        duplicate.set_current_language("en")
        duplicate.description = "Merged biography"
        duplicate.save()
        url = URL.objects.create(url="https://example.test/person-merge")  # ty: ignore[unresolved-attribute]  # Django dynamic manager
        canonical.urls.add(url)
        duplicate.urls.add(url)

        event = Event.objects.create()
        event.persons.add(canonical, duplicate)
        interview = Interview.objects.create(
            archive_id="MERGE-INTERVIEW",
            interviewee=duplicate,
            interviewer=duplicate,
        )
        extraction = Extraction.objects.create(
            identifier="MERGE-EXTRACTION",
            people_mentioned=duplicate,
        )
        relationship_type = RelationshipType.objects.create()
        relationship_type.set_current_language("en")
        relationship_type.name = "aunt"
        relationship_type.save()
        relationship = Relationship.objects.create(  # ty: ignore[unresolved-attribute]  # Django dynamic manager
            relationship_type=relationship_type,
            person_from=duplicate,
            person_to=relative,
        )
        self_relationship = Relationship.objects.create(  # ty: ignore[unresolved-attribute]  # Django dynamic manager
            relationship_type=relationship_type,
            person_from=duplicate,
            person_to=canonical,
        )

        merged_person, merged_ids = merge_person_records(
            canonical.pk,
            [duplicate.pk],
        )

        assert merged_person.pk == canonical.pk
        assert merged_ids == [duplicate.pk]
        assert not Person.objects.filter(pk=duplicate.pk).exists()
        assert merged_person.previous_family_name == "Stern"
        assert merged_person.gender == "female"
        assert merged_person.education == "Secondary school"
        assert merged_person.occupation_at_source == "Teacher"
        assert merged_person.lifespan_id == lifespan.pk
        assert merged_person.birth_place_id == birth_place.pk
        assert merged_person.death_place_id == death_place.pk
        merged_person.set_current_language("en")
        assert merged_person.description == "Merged biography"  # ty: ignore[unresolved-attribute]  # parler translated field
        assert list(event.persons.values_list("pk", flat=True)) == [canonical.pk]
        assert (
            Extraction.objects.get(pk=extraction.pk).people_mentioned_id == canonical.pk
        )
        interview.refresh_from_db()
        assert interview.interviewee_id == canonical.pk
        assert interview.interviewer_id == canonical.pk
        relationship.refresh_from_db()
        assert relationship.person_from_id == canonical.pk
        assert relationship.person_to_id == relative.pk
        assert not Relationship.objects.filter(pk=self_relationship.pk).exists()  # ty: ignore[unresolved-attribute]  # Django dynamic manager
        assert list(merged_person.urls.values_list("pk", flat=True)) == [url.pk]  # ty: ignore[unresolved-attribute]  # M2M manager

    def test_merge_rejects_conflicting_external_identifiers(self):
        canonical = Person.objects.create(
            identifier="MERGE-IDENTIFIER-A",
            given_name="Johanna",
            family_name="Kaminka",
        )
        duplicate = Person.objects.create(
            identifier="MERGE-IDENTIFIER-B",
            given_name="Johanna",
            family_name="Stern",
        )

        with self.assertRaises(PersonMergeError):
            merge_person_records(canonical.pk, [duplicate.pk])

        assert Person.objects.filter(pk=canonical.pk).exists()
        assert Person.objects.filter(pk=duplicate.pk).exists()
        assert Person.objects.get(pk=canonical.pk).previous_family_name == ""
