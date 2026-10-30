from django.test import SimpleTestCase

from tradepilot_apps.common.exceptions import ValidationErrors
from tradepilot_apps.dictionary.models import FieldDefinition
from tradepilot_apps.dictionary.value_validation import validate_field_value


def field(data_type: str, **extra) -> FieldDefinition:
    return FieldDefinition(field_key="test.field", data_type=data_type, **extra)


class ValueValidationTests(SimpleTestCase):
    def accepts(self, data_type: str, value, expected=None, **extra) -> None:
        self.assertEqual(validate_field_value(field(data_type, **extra), value), value if expected is None else expected)

    def rejects(self, data_type: str, value, **extra) -> None:
        with self.assertRaises(ValidationErrors):
            validate_field_value(field(data_type, **extra), value)

    def test_nothing_is_not_a_value(self) -> None:
        self.rejects("TEXT", None)

    def test_text(self) -> None:
        self.accepts("TEXT", "  Retailer  ", "Retailer")
        self.rejects("TEXT", "   ")
        self.rejects("TEXT", 5)
        self.rejects("TEXT", "x" * 256)
        self.accepts("LONG_TEXT", "x" * 5000)
        self.rejects("LONG_TEXT", "x" * 20001)

    def test_numbers(self) -> None:
        self.accepts("NUMBER", 12)
        self.accepts("NUMBER", 1.5)
        self.rejects("NUMBER", "12")
        self.rejects("NUMBER", True)
        self.accepts("DECIMAL", "12.50")
        self.accepts("DECIMAL", 3, "3")
        self.rejects("DECIMAL", "abc")
        self.rejects("DECIMAL", "NaN")
        self.rejects("DECIMAL", True)

    def test_boolean(self) -> None:
        self.accepts("BOOLEAN", False)
        self.rejects("BOOLEAN", "yes")
        self.rejects("BOOLEAN", 1)

    def test_dates(self) -> None:
        self.accepts("DATE", "2026-12-31")
        self.rejects("DATE", "31-12-2026")
        self.rejects("DATE", "2026-13-01")
        self.accepts("DATETIME", "2026-12-31T10:00:00+00:00")
        self.rejects("DATETIME", "2026-12-31T10:00:00")  # no timezone
        self.rejects("DATETIME", "tomorrow")

    def test_enum_error_lists_the_allowed_values(self) -> None:
        self.accepts("ENUM", "LOW", enum_values=["LOW", "HIGH"])
        with self.assertRaises(ValidationErrors) as raised:
            validate_field_value(field("ENUM", enum_values=["LOW", "HIGH"]), "MID")
        self.assertIn("LOW, HIGH", str(raised.exception.errors))
        self.rejects("ENUM", "LOW", enum_values=None)

    def test_formatted_text(self) -> None:
        self.accepts("URL", "https://example.com/a")
        self.rejects("URL", "ftp://example.com")
        self.rejects("URL", "example.com")
        self.accepts("EMAIL", " Buyer@Example.COM ", "buyer@example.com")
        self.rejects("EMAIL", "nope")
        self.accepts("PHONE", "+1 (555) 010-0000")
        self.rejects("PHONE", "call me")
        self.accepts("COUNTRY", "in", "IN")
        self.rejects("COUNTRY", "IND")
        self.accepts("CURRENCY", "usd", "USD")
        self.rejects("CURRENCY", "US")

    def test_lists_take_one_element_or_many(self) -> None:
        self.accepts("LIST", ["Amazon", "eBay"])
        self.accepts("LIST", "Amazon", ["Amazon"])
        self.rejects("LIST", [])
        self.rejects("LIST", [{"a": 1}])
        self.rejects("LIST", [True])
        self.accepts("LIST", ["  Amazon "], ["Amazon"])

    def test_json_takes_anything(self) -> None:
        self.accepts("JSON", {"a": [1, 2]})

    def test_errors_name_the_field(self) -> None:
        with self.assertRaises(ValidationErrors) as raised:
            validate_field_value(field("NUMBER"), "x")
        self.assertIn("test.field", raised.exception.errors[0])
