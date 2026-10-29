from rest_framework import serializers


class StrictChoiceField(serializers.ChoiceField):
    """A choice field whose error lists the allowed values, so a client can fix the request."""

    def __init__(self, choices, **kwargs) -> None:
        super().__init__(choices, **kwargs)
        allowed = ", ".join(str(value) for value in self.choices)
        self.error_messages["invalid_choice"] = '"{input}" is not a valid choice. Allowed values: ' + allowed
