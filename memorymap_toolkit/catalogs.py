"""Helpers for loading the project's data-specific gettext catalogs."""

import gettext
import re
from functools import lru_cache

from django.conf import settings
from django.utils import translation

# A date label token: either an ordinal number followed by a word ("1. Weltkrieg",
# "28. Dezember") or a single word. A word is a run of letters with an optional
# trailing period, so that abbreviations such as "ca." and "Apr." are looked up
# as one token.
_DATE_TOKEN_RE = re.compile(
    r"(?<![\d.])(?P<num>\d+)(?P<sep>\.\s*)(?P<noun>[^\W\d_]+\.?)"
    r"|(?P<word>[^\W\d_]+\.?)"
)


@lru_cache(maxsize=None)
def _catalog(domain, language_code):
    """Return the message mapping for a domain and language.

    When no ``.mo`` file exists, gettext returns ``NullTranslations``, which has
    no message mapping. In that case an empty dict is returned so callers fall
    back to the source message.
    """
    locale_root = str(settings.LOCALE_PATHS[0])
    translations = gettext.translation(
        domain,
        localedir=locale_root,
        languages=[language_code],
        fallback=True,
    )
    return getattr(translations, "_catalog", {})


def catalog_pgettext(domain, context, message, language_code=None):
    """Translate a context-specific data value with the active locale.

    Falls back to ``message`` when no translation is available.
    """
    language_code = (
        language_code or translation.get_language() or settings.LANGUAGE_CODE
    )
    messages = _catalog(domain, language_code)
    contextual_key = f"{context}\x04{message}"
    return messages.get(contextual_key, message)


def localized_date_label(label, language_code=None):
    """Translate a source ``date_label`` word by word with the active locale.

    Numbers, separators, and punctuation are kept as written. Each word is looked
    up on its own in the ``dates`` catalog (context ``date-word``, lowercased
    message), so phrases such as ``Anfang Oktober 1938`` are composed from the
    words ``Anfang`` and ``Oktober`` rather than translated as a whole. A word
    without a translation is kept unchanged. The first letter is capitalized when
    the label starts with a capitalized word.

    One construction needs word reordering: an ordinal before a noun, as in
    ``1. Weltkrieg``. If the noun has a template in context ``date-ordinal-noun``,
    the template is filled with the ordinal from context ``date-ordinal`` (the
    number followed by a period when that has no entry), giving ``World War I``
    or ``Prima guerra mondiale``.
    """
    label = " ".join((label or "").split())
    if not label:
        return label
    language_code = (
        language_code or translation.get_language() or settings.LANGUAGE_CODE
    )

    def translate(match):
        if match.group("word") is None:
            return _translate_ordinal_phrase(match, language_code)
        word = match.group("word")
        translated = _translate_date_word(word, language_code)
        if translated is None:
            return word
        if match.start() == 0 and word[0].isupper():
            return translated[:1].upper() + translated[1:]
        return translated

    return _DATE_TOKEN_RE.sub(translate, label)


def _date_message(context, key, language_code):
    return _catalog("dates", language_code).get(f"{context}\x04{key}")


def _translate_ordinal_phrase(match, language_code):
    """Translate ``<number>. <noun>``, reordering it when the noun has a template."""
    number, separator, noun = match.group("num", "sep", "noun")
    template = _date_message("date-ordinal-noun", noun.lower(), language_code)
    if template:
        ordinal = _date_message("date-ordinal", number, language_code)
        return template % {"ordinal": ordinal or f"{number}."}
    return number + separator + (_translate_date_word(noun, language_code) or noun)


def _translate_date_word(word, language_code):
    """Return the translation of one date word, or None when it has none."""
    key = word.lower()
    translated = _date_message("date-word", key, language_code)
    if translated:
        return translated
    if key.endswith("."):
        translated = _date_message("date-word", key[:-1], language_code)
        if translated:
            return translated + "."
    return None


def localized_event_description(event, language_code=None):
    return catalog_pgettext(
        "events",
        f"event:{event.pk}",
        event.description,
        language_code,
    )


def localized_concept_label(concept, language_code=None):
    language_code = (
        language_code or translation.get_language() or settings.LANGUAGE_CODE
    )
    return concept.safe_translation_getter(
        "label",
        language_code=language_code,
        any_language=False,
    )


def localized_person_description(person, language_code=None):
    return catalog_pgettext(
        "people",
        "prosecuted-group",
        person.description,
        language_code,
    )


def localized_person_field(person, field_name, language_code=None):
    value = getattr(person, field_name, "")
    if not value:
        return value
    return catalog_pgettext(
        "people",
        f"person:{field_name}",
        value,
        language_code,
    )
