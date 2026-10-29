from django.test import SimpleTestCase
from rest_framework.parsers import JSONParser
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.test import APIRequestFactory

from tradepilot.config import configurations
from tradepilot_apps.common.dataclasses.get_all import GetAll
from tradepilot_apps.common.serializer_validations import SerializerValidations
from tradepilot_apps.common.serializers.request.get import GetSerializer
from tradepilot_apps.common.serializers.request.get_all import GetAllSerializer


class GetAllSerializerTests(SimpleTestCase):
    def test_defaults(self) -> None:
        serializer = GetAllSerializer(data={})
        self.assertTrue(serializer.is_valid(), serializer.errors)
        params = serializer.create(serializer.validated_data)
        self.assertIsInstance(params, GetAll)
        self.assertEqual((params.page_num, params.limit, params.sort_order), (1, configurations.pagination_count, "asc"))
        self.assertIsNone(params.from_date)
        self.assertEqual(params.values_list, [])
        self.assertFalse(params.is_descending)

    def test_bounds_and_choices_are_enforced(self) -> None:
        bad_inputs = [
            {"page_num": 0},
            {"limit": 0},
            {"limit": configurations.pagination_max_limit + 1},
            {"sort_order": "sideways"},
            {"values": "name; DROP TABLE x"},
            {"from_date": "2026-01-01"},
        ]
        for data in bad_inputs:
            with self.subTest(data=data):
                self.assertFalse(GetAllSerializer(data=data).is_valid())

    def test_dates_use_dd_mm_yy_and_cover_the_whole_day(self) -> None:
        serializer = GetAllSerializer(data={"from_date": "05-03-26", "to_date": "06-03-26"})
        self.assertTrue(serializer.is_valid(), serializer.errors)
        params = serializer.create(serializer.validated_data)
        self.assertEqual((params.from_date.hour, params.from_date.minute), (0, 0))
        self.assertEqual((params.to_date.hour, params.to_date.minute), (23, 59))
        self.assertIsNotNone(params.from_date.tzinfo)

    def test_from_date_after_to_date_is_rejected(self) -> None:
        self.assertFalse(GetAllSerializer(data={"from_date": "07-03-26", "to_date": "06-03-26"}).is_valid())

    def test_values_list_splits_comma_separated_columns(self) -> None:
        serializer = GetSerializer(data={"values": "companyId,owner.name"})
        self.assertTrue(serializer.is_valid(), serializer.errors)
        self.assertEqual(serializer.create(serializer.validated_data).values_list, ["companyId", "owner.name"])


class SerializerValidationsTests(SimpleTestCase):
    factory = APIRequestFactory()

    @staticmethod
    def controller() -> object:
        @SerializerValidations(serializer=GetAllSerializer).validate
        def get_all(request: Request) -> Response:
            return Response({"params": request.params})

        return get_all

    def test_valid_get_exposes_typed_params_with_present_url(self) -> None:
        request = Request(self.factory.get("/api/v1/x/get_all/", {"limit": "5", "page_num": "2"}))
        response = self.controller()(request)
        params = response.data["params"]
        self.assertEqual((params.limit, params.page_num), (5, 2))
        self.assertEqual(params.present_url, "http://testserver/api/v1/x/get_all/?limit=5&page_num=2")
        self.assertIsNone(params.user_id)

    def test_invalid_input_returns_400_envelope_without_calling_the_controller(self) -> None:
        request = Request(self.factory.get("/api/v1/x/get_all/", {"limit": "0"}))
        response = self.controller()(request)
        self.assertEqual(response.status_code, 400)
        self.assertFalse(response.data["status"])
        self.assertIn("limit", response.data["error"][0])

    def test_json_body_wins_over_query_string_on_a_clash(self) -> None:
        raw = self.factory.post("/api/v1/x/create/?limit=5", {"limit": 7}, format="json")
        request = Request(raw, parsers=[JSONParser()])
        response = self.controller()(request)
        self.assertEqual(response.data["params"].limit, 7)
