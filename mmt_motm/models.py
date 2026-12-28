from django.contrib.gis.db import models
from django.template.defaultfilters import date as date_filter
from django.utils.translation import gettext_lazy as _
from parler.models import TranslatableModel, TranslatedFields

from memorymap_toolkit.catalogs import (
    localized_concept_label,
    localized_date_label,
    localized_event_description,
    localized_person_description,
    localized_person_field,
)

from .language_names import language_name


class Timespan(models.Model):
    CERTAINTY_CHOICES = [
        ("certain", _("Certain")),
        ("estimated", _("Estimated")),
        ("probable", _("Probable")),
        ("uncertain", _("Uncertain")),
        ("disputed", _("Disputed")),
        ("unknown", _("Unknown")),
    ]

    start = models.DateField(null=True, blank=True)
    end = models.DateField(null=True, blank=True)
    # Source date text (the chronotopoi ``date_label``), shown instead of the
    # formatted dates when present and translated word by word.
    label = models.CharField(max_length=200, blank=True, default="")
    certainty = models.CharField(
        max_length=20,
        choices=CERTAINTY_CHOICES,
        null=True,
        blank=True,
    )

    def __str__(self):
        if self.label:
            return localized_date_label(self.label)
        fmt = "j N Y"
        if self.start and self.end and self.start != self.end:
            return f"{date_filter(self.start, fmt)} – {date_filter(self.end, fmt)}"
        if self.start:
            return date_filter(self.start, fmt)
        if self.end:
            return date_filter(self.end, fmt)
        return "—"

    CERTAINTY_ICONS = {
        "estimated": ("fa-clock", _("Estimated date")),
        "probable": ("fa-question-circle", _("Probable date")),
        "uncertain": ("fa-exclamation-triangle", _("Uncertain date")),
        "disputed": ("fa-balance-scale", _("Disputed date")),
    }

    @property
    def certainty_icon(self):
        """Return (icon_class, tooltip) tuple or None if certain/unset."""
        return self.CERTAINTY_ICONS.get(self.certainty)


# This class contains all URLs used in the project
class URL(models.Model):
    url = models.URLField(unique=True)

    def __str__(self):
        return self.url


# This class contains all regions
class LocationRegion(TranslatableModel):
    name = models.CharField(max_length=100)
    translations = TranslatedFields(
        description=models.TextField(blank=True),
    )

    polygon = models.MultiPolygonField(null=True, blank=True)

    wikidata_id = models.CharField(max_length=30, blank=True, null=True)
    geonames_id = models.CharField(max_length=20, blank=True, null=True)

    # To allow for a foreign key to another LocationRegion
    # allowing structures such as State > Region > City etc.
    part_of = models.ForeignKey(
        "self",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="subregions",
    )

    urls = models.ManyToManyField("URL", blank=True, related_name="regions")

    def __str__(self):
        return self.name


# This class contains all Points part of Region
class LocationPoint(TranslatableModel):
    current_name = models.CharField(max_length=100)

    # Alternative or historical names
    alternate_names = models.TextField(blank=True)

    postal_address = models.CharField(max_length=200, blank=True)

    translations = TranslatedFields(
        description=models.TextField(blank=True),
    )

    # Geographic coordinates (latitude/longitude point)
    location = models.PointField(null=True, blank=True)

    # External identifiers
    wikidata_id = models.CharField(max_length=30, blank=True, null=True)
    geonames_id = models.CharField(max_length=20, blank=True, null=True)

    # The region this point belongs to (e.g., city, state, country)
    region = models.ForeignKey(
        "LocationRegion",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="points",
    )

    # Related URLs (references, sources, etc.)
    urls = models.ManyToManyField("URL", blank=True, related_name="points")

    # Corresponding concept (e.g. from GO taxonomy)
    concept = models.OneToOneField(
        "Concept",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="location_point",
    )

    def __str__(self):
        return self.current_name


# This class contains all the various Events from a person life that are registered
class Event(TranslatableModel):
    # Single source of truth for lifecycle stages. Colors reach the map JS
    # through LIFECYCLE_ICON_COLORS (see templates/mmt_map/_category_colors.html).
    LIFECYCLE_CONFIG = {
        "alte_heimat": {
            "label": _("Alte Heimat"),
            "icon": "fa-baby-carriage",
            "color": "#207ab7",
        },  # or fa-monument
        "auswanderung": {
            "label": _("Auswanderung"),
            "icon": "fa-person-walking",
            "color": "#df2e1b",
        },  # or fa-ship
        "neue_heimat": {
            "label": _("Neue Heimat"),
            "icon": "fa-house-flag",
            "color": "#1e854a",
        },
        "reise_zurueck": {
            "label": _("Reise zurück"),
            "icon": "fa-route",
            "color": "#9b59b6",
        },
        "altro": {
            "label": _("Altro"),
            "icon": "fa-flag",
            "color": "#667879",
        },  # fa-ellipsis-h
    }

    LIFECYCLE_CHOICES = [(k, v["label"]) for k, v in LIFECYCLE_CONFIG.items()]
    LIFECYCLE_ICONS = {k: v["icon"] for k, v in LIFECYCLE_CONFIG.items()}
    LIFECYCLE_ICON_COLORS = {v["icon"]: v["color"] for v in LIFECYCLE_CONFIG.values()}
    LIFECYCLE_DEFAULT = "altro"

    @classmethod
    def lifecycle_sql_case(cls, column='"e"."lifecycle"'):
        """Build a SQL CASE expression mapping lifecycle → icon."""
        whens = " ".join(
            "WHEN '{}' THEN '{}'".format(key, cfg["icon"])
            for key, cfg in cls.LIFECYCLE_CONFIG.items()
            if key != cls.LIFECYCLE_DEFAULT
        )
        default_icon = cls.LIFECYCLE_CONFIG[cls.LIFECYCLE_DEFAULT]["icon"]
        return f"CASE {column} {whens} ELSE '{default_icon}' END"

    timespan = models.ForeignKey(
        "Timespan",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="events",
    )

    translations = TranslatedFields(
        description=models.TextField(blank=True),
    )

    lifecycle = models.CharField(
        max_length=20, choices=LIFECYCLE_CHOICES, default=LIFECYCLE_DEFAULT, blank=True
    )

    # Source URLs or references
    urls = models.ManyToManyField("URL", blank=True, related_name="events")

    # Indicates whether the event is confirmed
    is_confirmed = models.BooleanField(default=False)

    # Starting location of the event
    start_location = models.ForeignKey(
        "LocationPoint",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="events_started",
    )

    # Ending location of the event
    end_location = models.ForeignKey(
        "LocationPoint",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="events_ended",
    )

    # Persons related to the event
    persons = models.ManyToManyField("Person", blank=True, related_name="events")

    # Concepts associated with the event
    concepts = models.ManyToManyField("Concept", blank=True, related_name="events")

    @property
    def lifecycle_icon(self):
        return self.LIFECYCLE_ICONS.get(
            self.lifecycle, self.LIFECYCLE_CONFIG[self.LIFECYCLE_DEFAULT]["icon"]
        )

    @property
    def lifecycle_color(self):
        cfg = self.LIFECYCLE_CONFIG.get(
            self.lifecycle, self.LIFECYCLE_CONFIG[self.LIFECYCLE_DEFAULT]
        )
        return cfg["color"]

    @property
    def localized_description(self):
        return localized_event_description(self)

    def __str__(self):
        if self.timespan:
            return f"Event {self.timespan}"
        return "Event"


# This class contains all the People linked to the Project
class Person(TranslatableModel):
    # External archive identifiers
    identifier = models.CharField(
        max_length=100, unique=True, null=True, blank=True, db_index=True
    )

    given_name = models.CharField(max_length=100)
    family_name = models.CharField(max_length=100)

    previous_given_name = models.CharField(max_length=100, blank=True)
    previous_family_name = models.CharField(max_length=100, blank=True)

    lifespan = models.ForeignKey(
        "Timespan",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="persons",
    )

    gender = models.CharField(max_length=50, blank=True)

    education = models.TextField(blank=True, default="")
    occupation_at_emigration = models.TextField(blank=True, default="")
    occupation_at_source = models.TextField(blank=True, default="")
    residence_at_source = models.TextField(blank=True, default="")

    # Description or biography
    translations = TranslatedFields(
        description=models.TextField(blank=True),
    )

    # Place of birth
    birth_place = models.ForeignKey(
        "LocationPoint",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="people_born_here",
    )

    # Place of death
    death_place = models.ForeignKey(
        "LocationPoint",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="people_died_here",
    )

    # Related URLs (sources, references)
    urls = models.ManyToManyField("URL", blank=True, related_name="persons")

    def __str__(self):
        return f"{self.given_name} {self.family_name}"

    @property
    def localized_description(self):
        return localized_person_description(self)

    @property
    def localized_education(self):
        return localized_person_field(self, "education")

    @property
    def localized_occupation_at_emigration(self):
        return localized_person_field(self, "occupation_at_emigration")

    @property
    def localized_occupation_at_source(self):
        return localized_person_field(self, "occupation_at_source")


# This class contains all RelationshipType
class RelationshipType(TranslatableModel):
    translations = TranslatedFields(
        name=models.CharField(max_length=50),
    )
    original_label = models.CharField(max_length=100, blank=True)

    def __str__(self) -> str:
        return str(self.name)  # ty: ignore[unresolved-attribute]  # parler translated field


# This class contains all Relationship among People
class Relationship(models.Model):
    relationship_type = models.ForeignKey(
        "RelationshipType", on_delete=models.CASCADE, related_name="relationships"
    )

    # Timespan of the relationship (if applicable)
    timespan = models.ForeignKey(
        "Timespan",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="relationships",
    )

    description = models.TextField(blank=True)

    # Related URLs (sources, references)
    urls = models.ManyToManyField("URL", blank=True, related_name="relationships")

    # Person who initiates or is the source of the relationship
    person_from = models.ForeignKey(
        "Person", on_delete=models.CASCADE, related_name="relationships_from"
    )

    # Person who is the target of the relationship
    person_to = models.ForeignKey(
        "Person", on_delete=models.CASCADE, related_name="relationships_to"
    )

    def __str__(self):
        return f"{self.person_from} -> {self.relationship_type} -> {self.person_to}"


class Interview(TranslatableModel):
    # Archive identifier (external system)
    archive_id = models.CharField(max_length=100, unique=True)

    # Recording identifier (e.g., audio/video file ID)
    recording_id = models.CharField(max_length=100, blank=True)

    interview_type = models.CharField(max_length=100, blank=True)

    date = models.DateField(null=True, blank=True)

    place = models.CharField(max_length=200, blank=True)

    translations = TranslatedFields(
        description=models.TextField(blank=True),
    )

    # Related URLs (sources, references)
    urls = models.ManyToManyField("URL", blank=True, related_name="interviews")

    # The person conducting the interview
    interviewer = models.ForeignKey(
        "Person",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="interviews_conducted",
    )

    # The person being interviewed
    interviewee = models.ForeignKey(
        "Person",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="interviews_received",
    )

    def __str__(self):
        return self.archive_id


class Extraction(TranslatableModel):
    # beleg_id - External archive identifiers
    identifier = models.CharField(
        max_length=100, unique=True, null=True, blank=True, db_index=True
    )

    # betrifft_personen
    people_mentioned = models.ForeignKey(
        "Person",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="relates_to_person",
    )

    # timecode
    timecode = models.CharField(max_length=200, blank=True)

    # themen
    concepts = models.ManyToManyField(
        "Concept", blank=True, related_name="relates_to_concept"
    )

    # zitat
    quote = models.TextField(blank=True)

    # markierung - imported as a priority rank (1=gelb/high, 2=cyan/medium,
    # 3=ohne/low); the color-to-priority mapping happens at import time.
    PRIORITY_HIGH = 1
    PRIORITY_MEDIUM = 2
    PRIORITY_LOW = 3
    PRIORITY_CHOICES = (
        (PRIORITY_HIGH, _("High")),
        (PRIORITY_MEDIUM, _("Medium")),
        (PRIORITY_LOW, _("Low")),
    )
    priority = models.PositiveSmallIntegerField(
        choices=PRIORITY_CHOICES, null=True, blank=True
    )

    event = models.ForeignKey(
        "Event",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="relates_to_event",
    )
    event_confidence = models.CharField(max_length=200, blank=True)

    # notizien
    translations = TranslatedFields(
        notes=models.TextField(blank=True),
    )

    # ISO 639-1 language code detected from quote text
    language = models.CharField(max_length=10, blank=True)

    interview = models.ForeignKey(
        "Interview",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="extracted_from",
    )

    def __str__(self):
        return f"Extraction {self.identifier}"

    @property
    def language_label(self):
        """Return a human-readable language name for the ISO code."""
        return language_name(str(self.language or ""))


class Concept(TranslatableModel):
    translations = TranslatedFields(
        label=models.CharField(max_length=200, blank=True),
    )
    icon = models.CharField(max_length=50, blank=True, default="")
    parent = models.ForeignKey(
        "self",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="children",
    )

    def __str__(self) -> str:
        return f"Concept {self.label}"  # ty: ignore[unresolved-attribute]  # parler translated field

    @property
    def localized_label(self):
        return localized_concept_label(self)

    def get_root(self):
        """Walk up the parent chain to find the root category."""
        node = self
        while node.parent_id:  # ty: ignore[unresolved-attribute]  # self-FK attribute
            node = node.parent  # ty: ignore[unresolved-attribute]  # self-FK attribute
        return node
