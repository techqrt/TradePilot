from django.db.models.expressions import OrderBy
from django.test import SimpleTestCase
from rest_framework import serializers

from tradepilot_apps.common.dataclasses.get_all import GetAll
from tradepilot_apps.common.exceptions import ValidationErrors
from tradepilot_apps.common.mapper import ColumnMapper
from tradepilot_apps.common.model_helpers import case_insensitive, validated_named_filters
from tradepilot_apps.common.pagination import paginate
from tradepilot_apps.common.serializers.fields import OptionalIntegerField
from tradepilot_apps.common.serializers.request.get_all import GetAllSerializer
from tradepilot_apps.common.utils import Utils


class PaginateTests(SimpleTestCase):
    ROWS = list(range(1, 8))

    def test_a_page_with_the_total_pages_and_rows(self) -> None:
        self.assertEqual(paginate(self.ROWS, 1, 3), ([1, 2, 3], 3, 7))
        self.assertEqual(paginate(self.ROWS, 3, 3), ([7], 3, 7))

    def test_no_rows_is_one_empty_page(self) -> None:
        self.assertEqual(paginate([], 1, 10), ([], 1, 0))

    def test_a_page_past_the_end_is_a_validation_error(self) -> None:
        with self.assertRaises(ValidationErrors) as caught:
            paginate(self.ROWS, 4, 3)
        self.assertIn("page_num", str(caught.exception.errors))
        with self.assertRaises(ValidationErrors):
            paginate([], 2, 10)

    def test_the_total_count_is_added_to_the_page_only_when_given(self) -> None:
        self.assertEqual(Utils.add_page_parameter([], 1, 1, None, total_count=0)["totalCount"], 0)
        self.assertNotIn("totalCount", Utils.add_page_parameter([], 1, 1, None))


class NamedFilterTests(SimpleTestCase):
    def test_values_keep_their_type_and_unsent_filters_are_dropped(self) -> None:
        sent = {"country_code": "GB", "owner_id": 4, "entity_kind": None}
        self.assertEqual(validated_named_filters(sent, {"country_code", "owner_id", "entity_kind"}), {"country_code": "GB", "owner_id": 4})
        self.assertEqual(validated_named_filters(None, {"a"}), {})

    def test_a_column_that_is_not_allowed_is_refused_even_without_a_value(self) -> None:
        for filters in ({"password": "x"}, {"is_active": None}):
            with self.subTest(filters=filters), self.assertRaises(ValidationErrors):
                validated_named_filters(filters, {"country_code"})


class CaseInsensitiveOrderTests(SimpleTestCase):
    def test_only_the_named_columns_change(self) -> None:
        order = case_insensitive(["display_name", "company_id"], {"display_name"})
        self.assertIsInstance(order[0], OrderBy)
        self.assertFalse(order[0].descending)
        self.assertEqual(order[1], "company_id")

    def test_descending_stays_descending(self) -> None:
        order = case_insensitive(["-display_name", "-created_at"], {"display_name"})
        self.assertTrue(order[0].descending)
        self.assertEqual(order[1], "-created_at")


class ExampleMapper(ColumnMapper):
    mapped_columns_name = {"example_id": "exampleId", "display_name": "displayName"}


class MapperOrderingTests(SimpleTestCase):
    def test_sort_and_filter_names_become_columns(self) -> None:
        mapper = ExampleMapper()
        self.assertEqual(mapper.ordering_for("displayName", False), "display_name")
        self.assertEqual(mapper.ordering_for("displayName", True), "-display_name")
        self.assertIsNone(mapper.ordering_for("", True))
        self.assertEqual(mapper.filter_column_for("exampleId"), "example_id")
        self.assertEqual(mapper.filter_column_for(""), "")

    def test_an_unmapped_name_is_refused(self) -> None:
        mapper = ExampleMapper()
        for call in (lambda: mapper.ordering_for("password", False), lambda: mapper.filter_column_for("is_active")):
            with self.assertRaises(ValidationErrors):
                call()


class OptionalIntegerFieldTests(SimpleTestCase):
    class Example(serializers.Serializer):
        owner_id = OptionalIntegerField(min_value=1)

    def validated(self, data: dict) -> dict:
        serializer = self.Example(data=data)
        self.assertTrue(serializer.is_valid(), serializer.errors)
        return serializer.validated_data

    def test_blank_missing_and_null_mean_not_sent(self) -> None:
        for data in ({}, {"owner_id": ""}, {"owner_id": None}):
            with self.subTest(data=data):
                self.assertIsNone(self.validated(data)["owner_id"])

    def test_a_number_passes_and_bad_values_fail(self) -> None:
        self.assertEqual(self.validated({"owner_id": "7"})["owner_id"], 7)
        for bad in ("abc", 0, -1):
            with self.subTest(bad=bad):
                self.assertFalse(self.Example(data={"owner_id": bad}).is_valid())


class ListSerializerExtensionTests(SimpleTestCase):
    def test_a_subclass_builds_its_own_dataclass(self) -> None:
        class Extra(GetAll):
            pass

        class ExtraSerializer(GetAllSerializer):
            dataclass_type = Extra

        serializer = ExtraSerializer(data={"limit": 5})
        self.assertTrue(serializer.is_valid())
        self.assertIsInstance(serializer.create(serializer.validated_data), Extra)
        plain = GetAllSerializer(data={})
        self.assertTrue(plain.is_valid())
        self.assertIs(type(plain.create(plain.validated_data)), GetAll)

    def test_building_the_dataclass_does_not_change_the_validated_data(self) -> None:
        serializer = GetAllSerializer(data={"from_date": "01-02-26"})
        self.assertTrue(serializer.is_valid())
        before = serializer.validated_data["from_date"]
        serializer.create(serializer.validated_data)
        self.assertEqual(serializer.validated_data["from_date"], before)


class FilteredListSerializerTests(SimpleTestCase):
    def build(self):
        from tradepilot_apps.common.serializers.request.get_all import FilteredGetAllSerializer

        class Example(FilteredGetAllSerializer):
            filter_names = ("module", "owner_id")
            module = serializers.CharField(required=False, allow_blank=True, default=None)
            owner_id = OptionalIntegerField(min_value=1)

        return Example

    def validated(self, data: dict) -> dict:
        serializer = self.build()(data=data)
        self.assertTrue(serializer.is_valid(), serializer.errors)
        return serializer.validated_data

    def test_blank_and_missing_filters_both_mean_not_sent(self) -> None:
        for data in ({}, {"module": "", "owner_id": ""}):
            with self.subTest(data=data):
                result = self.validated(data)
                self.assertEqual((result["module"], result["owner_id"]), (None, None))

    def test_zero_is_a_value_and_not_a_missing_filter(self) -> None:
        from tradepilot_apps.common.serializers.request.get_all import FilteredGetAllSerializer

        class Example(FilteredGetAllSerializer):
            filter_names = ("min_confidence", "flag")
            min_confidence = OptionalIntegerField(min_value=0)
            flag = serializers.BooleanField(required=False, default=None)

        serializer = Example(data={"min_confidence": 0, "flag": False})
        self.assertTrue(serializer.is_valid(), serializer.errors)
        self.assertEqual((serializer.validated_data["min_confidence"], serializer.validated_data["flag"]), (0, False))
        blank = Example(data={"min_confidence": ""})
        self.assertTrue(blank.is_valid())
        self.assertIsNone(blank.validated_data["min_confidence"])

    def test_a_given_filter_is_kept_and_the_common_checks_still_apply(self) -> None:
        self.assertEqual(self.validated({"module": "PEOPLE", "owner_id": "4"})["owner_id"], 4)
        self.assertFalse(self.build()(data={"from_date": "02-01-26", "to_date": "01-01-26"}).is_valid())


class PageOfTests(SimpleTestCase):
    def test_a_page_is_mapped_and_carries_the_paging_fields(self) -> None:
        from types import SimpleNamespace

        class Mapper:
            def mapper(self, rows):
                return [{"id": row} for row in rows]

        params = SimpleNamespace(page_num=2, limit=2, present_url="http://testserver/x/?limit=2&page_num=2")
        from tradepilot_apps.common.pagination import page_of

        page = page_of([1, 2, 3, 4, 5], Mapper(), params)
        self.assertEqual((page["data"], page["presentPage"], page["totalPage"], page["totalCount"]), ([{"id": 3}, {"id": 4}], 2, 3, 5))
        self.assertIn("page_num=3", page["nextPageUrl"])
        self.assertIn("page_num=1", page["previousPageUrl"])
