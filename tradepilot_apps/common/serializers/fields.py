from django.utils import timezone
from rest_framework import serializers

from tradepilot.constants import Constants


class StrictChoiceField(serializers.ChoiceField):
    """A choice field whose error lists the allowed values, so a client can fix the request."""

    def __init__(self, choices, **kwargs) -> None:
        super().__init__(choices, **kwargs)
        allowed = ", ".join(str(value) for value in self.choices)
        self.error_messages["invalid_choice"] = '"{input}" is not a valid choice. Allowed values: ' + allowed


class OptionalIntegerField(serializers.IntegerField):
    """For optional filters: a blank value (`?owner_id=`) means the filter was not sent, not an error."""

    def __init__(self, **kwargs) -> None:
        kwargs.setdefault("required", False)
        kwargs.setdefault("allow_null", True)
        kwargs.setdefault("default", None)
        super().__init__(**kwargs)

    def run_validation(self, data=serializers.empty):
        return None if data == "" else super().run_validation(data)


class OptionalDateTimeField(serializers.DateTimeField):
    """For optional range filters: ISO 8601 date and time, and a blank value (`?due_from=`) means not sent."""

    def __init__(self, **kwargs) -> None:
        kwargs.setdefault("required", False)
        kwargs.setdefault("allow_null", True)
        kwargs.setdefault("default", None)
        super().__init__(**kwargs)

    def run_validation(self, data=serializers.empty):
        return None if data == "" else super().run_validation(data)


class StrictCharField(serializers.CharField):
    """Text only: a number is refused instead of being turned into text."""

    default_error_messages = {"not_text": Constants.text_required}

    def to_internal_value(self, data):
        if not isinstance(data, str):
            self.fail("not_text")
        return super().to_internal_value(data)


class StrictBooleanField(serializers.BooleanField):
    """true or false (also as the words, as a form sends them): "yes", "on" and 1 are refused."""

    default_error_messages = {"not_boolean": Constants.boolean_required}

    def to_internal_value(self, data):
        if isinstance(data, bool):
            return data
        if isinstance(data, str) and data.lower() in ("true", "false"):
            return data.lower() == "true"
        self.fail("not_boolean")


class AwareDateTimeField(serializers.DateTimeField):
    """A date and time that says its zone. Without one the same text means a different moment to each reader."""

    default_error_messages = {"no_zone": Constants.zone_required}

    def enforce_timezone(self, value):
        if timezone.is_naive(value):
            self.fail("no_zone")
        return super().enforce_timezone(value)
