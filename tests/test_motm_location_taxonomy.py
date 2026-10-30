from django.test import TestCase
from django.utils.translation import override
from django.urls import reverse

from mmt_motm.models import (
    Concept,
    LocationPoint,
)
from mmt_motm.views import ConceptTaxonomyView, LocationTaxonomyView


class LocationTaxonomyViewTests(TestCase):
    def test_locations_taxonomy_uses_go_concept_hierarchy_and_location_links(self):
        go = Concept.objects.create()
        go.set_current_language("en")
        go.label = "GO – geographischer Ort"
        go.save()
        country = Concept.objects.create(parent=go)
        country.set_current_language("en")
        country.label = "Deutschland"
        country.save()
        city = Concept.objects.create(parent=country)
        city.set_current_language("en")
        city.label = "Berlin"
        city.save()
        location = LocationPoint.objects.create(
            current_name="Alexanderplatz",
            concept=city,
        )

        with override("de"):
            roots = list(LocationTaxonomyView().get_queryset())

        assert [root.pk for root in roots] == [country.pk]
        city_node = roots[0].taxonomy_children[0]
        assert city_node.pk == city.pk
        assert city_node.location_points == [location]
        assert city_node.location_link is None

    def test_location_taxonomy_page_renders_location_links_without_persons(self):
        go = Concept.objects.create()
        go.set_current_language("en")
        go.label = "GO – geographischer Ort"
        go.save()
        country = Concept.objects.create(parent=go)
        country.set_current_language("en")
        country.label = "Deutschland"
        country.save()
        city = Concept.objects.create(parent=country)
        city.set_current_language("en")
        city.label = "Berlin"
        city.save()
        location = LocationPoint.objects.create(
            current_name="Alexanderplatz",
            concept=city,
        )

        with override("de"):
            location_url = reverse("location_detail", args=[location.pk])
            city_url = reverse("concept_detail", args=[city.pk])
            response = self.client.get(reverse("location_taxonomy"))

        assert response.status_code == 200
        content = response.content.decode()
        assert f'href="{location_url}"' in content
        assert f'href="{city_url}"' in content
        assert "taxonomy-person" not in content

    def test_concept_and_locations_taxonomies_share_go_tree(self):
        go = Concept.objects.create()
        go.set_current_language("en")
        go.label = "GO – geographischer Ort"
        go.save()
        country = Concept.objects.create(parent=go)
        country.set_current_language("en")
        country.label = "Deutschland"
        country.save()
        city = Concept.objects.create(parent=country)
        city.set_current_language("en")
        city.label = "Berlin"
        city.save()
        location = LocationPoint.objects.create(
            current_name="Berlin",
            concept=city,
        )

        with override("de"):
            concept_roots = list(ConceptTaxonomyView().get_queryset())
            location_roots = list(LocationTaxonomyView().get_queryset())

        concept_go = next(root for root in concept_roots if root.pk == go.pk)
        concept_country = concept_go.taxonomy_children[0]
        concept_city = concept_country.taxonomy_children[0]
        location_city = location_roots[0].taxonomy_children[0]
        assert location_roots[0].pk == concept_country.pk
        assert location_city.pk == concept_city.pk
        assert (
            location_city.location_points == concept_city.location_points == [location]
        )
        assert location_city.location_link == concept_city.location_link == location

        concept_response = self.client.get(reverse("concept_taxonomy"))
        location_response = self.client.get(reverse("location_taxonomy"))
        assert concept_response.status_code == 200
        assert location_response.status_code == 200
        assert b'<details class="taxonomy-branch">' in concept_response.content
        assert b'<details class="taxonomy-branch">' in location_response.content
        country_url = reverse("concept_detail", args=[country.pk])
        assert f'href="{country_url}"'.encode() in concept_response.content
        assert b"Deutschland" in concept_response.content
        assert b"taxonomy-node-actions" not in concept_response.content
        assert b"taxonomy-node-actions" not in location_response.content
        assert b"Open concept" not in concept_response.content
        assert b"Open location" not in location_response.content

    def test_location_concept_url_redirects_to_location_detail(self):
        concept = Concept.objects.create()
        concept.set_current_language("en")
        concept.label = "Berlin"
        concept.save()
        location = LocationPoint.objects.create(
            current_name="Berlin",
            concept=concept,
        )

        response = self.client.get(reverse("concept_detail", args=[concept.pk]))

        assert response.status_code == 302
        assert response.url == reverse("location_detail", args=[location.pk])

    def test_unassigned_go_location_concept_url_redirects_to_location_detail(self):
        go = Concept.objects.create()
        go.set_current_language("en")
        go.label = "GO – geographischer Ort"
        go.save()
        city = Concept.objects.create(parent=go)
        city.set_current_language("en")
        city.label = "Berlin"
        city.save()
        location = LocationPoint.objects.create(current_name="Berlin")

        response = self.client.get(reverse("concept_detail", args=[city.pk]))

        assert response.status_code == 302
        assert response.url == reverse("location_detail", args=[location.pk])

    def test_locations_taxonomy_exposes_unassigned_points_only(self):
        go = Concept.objects.create()
        go.set_current_language("en")
        go.label = "GO – geographischer Ort"
        go.save()
        assigned_concept = Concept.objects.create(parent=go)
        assigned_concept.set_current_language("en")
        assigned_concept.label = "Assigned place"
        assigned_concept.save()
        assigned = LocationPoint.objects.create(
            current_name="Assigned",
            concept=assigned_concept,
        )
        unassigned = LocationPoint.objects.create(current_name="Unassigned")
        view = LocationTaxonomyView()
        view.object_list = Concept.objects.none()

        with override("de"):
            context = view.get_context_data()

        assert list(context["unassigned"]) == [unassigned]
        assert assigned not in context["unassigned"]

    def test_orphan_address_is_attached_to_matching_go_city(self):
        go = Concept.objects.create()
        go.set_current_language("en")
        go.label = "GO – geographischer Ort"
        go.save()
        country = Concept.objects.create(parent=go)
        country.set_current_language("en")
        country.label = "Deutschland"
        country.save()
        city = Concept.objects.create(parent=country)
        city.set_current_language("en")
        city.label = "Gießen"
        city.save()
        orphan = LocationPoint.objects.create(current_name="Gießen Marktplatz 15")
        view = LocationTaxonomyView()

        with override("de"):
            view.object_list = view.get_queryset()
            context = view.get_context_data()

        def find_node(nodes, label):
            for node in nodes:
                if node.label == label:
                    return node
                found = find_node(node.taxonomy_children, label)
                if found:
                    return found
            return None

        city_node = find_node(context["roots"], "Gießen")
        assert city_node is not None
        assert [point.pk for point in city_node.location_points] == [orphan.pk]
        assert orphan not in context["unassigned"]

    def test_reviewed_location_synonym_is_attached_to_canonical_go_node(self):
        go = Concept.objects.create()
        go.set_current_language("en")
        go.label = "GO – geographischer Ort"
        go.save()
        region = Concept.objects.create(parent=go)
        region.set_current_language("en")
        region.label = "Palästina – Israel"
        region.save()
        point = LocationPoint.objects.create(current_name="Israel")
        view = LocationTaxonomyView()

        with override("de"):
            view.object_list = view.get_queryset()
            context = view.get_context_data()

        assert context["roots"][0].label == "Palästina – Israel"
        assert [location.pk for location in context["roots"][0].location_points] == [
            point.pk
        ]
        assert point not in context["unassigned"]

    def test_koblenz_is_left_out_of_synonym_matching(self):
        go = Concept.objects.create()
        go.set_current_language("en")
        go.label = "GO – geographischer Ort"
        go.save()
        koblenz = Concept.objects.create(parent=go)
        koblenz.set_current_language("en")
        koblenz.label = "Koblenz"
        koblenz.save()
        point = LocationPoint.objects.create(current_name="Koblenz")
        view = LocationTaxonomyView()

        with override("de"):
            view.object_list = view.get_queryset()
            context = view.get_context_data()

        assert point in context["unassigned"]
