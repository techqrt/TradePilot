from django.test import SimpleTestCase
from rest_framework import serializers

from tradepilot_apps.common.serializers.fields import StrictChoiceField


class Sample(serializers.Serializer):
    kind = StrictChoiceField(choices=[("A", "Alpha"), ("B", "Beta")])


class StrictChoiceFieldTests(SimpleTestCase):
    def test_valid_value_is_accepted(self) -> None:
        serializer = Sample(data={"kind": "A"})
        self.assertTrue(serializer.is_valid())

    def test_error_lists_the_allowed_values(self) -> None:
        serializer = Sample(data={"kind": "Z"})
        self.assertFalse(serializer.is_valid())
        message = str(serializer.errors["kind"][0])
        self.assertIn('"Z" is not a valid choice', message)
        self.assertIn("Allowed values: A, B", message)
