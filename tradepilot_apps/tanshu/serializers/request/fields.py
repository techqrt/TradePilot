from rest_framework import serializers

from tradepilot_apps.common.serializers.fields import StrictCharField

MAX_ITEMS = 50
CURRENCY_PATTERN = r"^[A-Za-z]{3}$"


def text_list() -> serializers.ListField:
    """A list of short texts; send [] to clear it."""
    return serializers.ListField(child=StrictCharField(max_length=255, allow_blank=True), max_length=MAX_ITEMS, required=False)


def long_text() -> serializers.CharField:
    return StrictCharField(max_length=5000, required=False, allow_blank=True)
