from rest_framework import serializers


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
