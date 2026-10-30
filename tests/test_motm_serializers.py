from django.test import TestCase
from django.utils.translation import override

from mmt_motm.models import (
    Extraction,
    LocationPoint,
)
from mmt_motm.serializers import (
    ExtractionSerializer,
    LocationPointSerializer,
    TimespanSerializer,
)


class ExtractionSerializerTests(TestCase):
    def test_blank_notes_are_valid(self):
        serializer = ExtractionSerializer(
            data={"identifier": "E-blank-notes", "notes": ""}
        )

        assert serializer.is_valid(), serializer.errors


class TimespanSerializerTests(TestCase):
    def test_unknown_certainty_is_valid(self):
        serializer = TimespanSerializer(data={"certainty": "unknown"})

        assert serializer.is_valid(), serializer.errors


class ExtractionLanguageLabelTests(TestCase):
    def test_language_label_is_localized(self):
        extraction = Extraction(language="de")

        with override("de"):
            assert extraction.language_label == "Deutsch"

        with override("it"):
            assert extraction.language_label == "Tedesco"

    def test_language_label_preserves_empty_and_unknown_codes(self):
        assert Extraction(language="").language_label == ""
        assert Extraction(language="xx").language_label == "xx"


class LocationPointSerializerTests(TestCase):
    def test_update_coordinates_writes_point_field(self):
        location = LocationPoint.objects.create(current_name="Test location")
        serializer = LocationPointSerializer(
            location,
            data={"latitude": 50.59, "longitude": 8.67},
            partial=True,
        )

        assert serializer.is_valid(), serializer.errors
        serializer.save()
        location.refresh_from_db()

        assert location.location.y == 50.59
        assert location.location.x == 8.67
