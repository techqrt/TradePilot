from datetime import datetime, timezone
from decimal import Decimal

from django.test import SimpleTestCase

from tradepilot_apps.common.exceptions import ValidationErrors
from tradepilot_apps.common.mapper import ColumnMapper
from tradepilot_apps.common.utils import Utils


class ResponseEnvelopeTests(SimpleTestCase):
    def test_success_envelope(self) -> None:
        self.assertEqual(Utils.success_response_data("Created", {"id": 1}), {"status": True, "message": "Created", "data": {"id": 1}})
        self.assertEqual(Utils.success_response_data("Done"), {"status": True, "message": "Done"})
        self.assertEqual(Utils.success_response_data(None, []), {"status": True, "data": []})

    def test_error_envelope(self) -> None:
        self.assertEqual(
            Utils.error_response_data("Bad", ["why"]),
            {"status": False, "message": "Bad", "error": ["why"]},
        )


class PaginationTests(SimpleTestCase):
    URL = "http://testserver/api/v1/companies/company/get_all/?limit=10&page_num=2&search_key=acme"

    def test_missing_url_with_many_pages_does_not_crash(self) -> None:
        # PMS defect 2: this raised TypeError when present_url was None.
        page = Utils.add_page_parameter(["row"], page_num=2, total_page=5, present_url=None)
        self.assertEqual(page, {"data": ["row"], "presentPage": 2, "totalPage": 5})

    def test_single_page_has_no_links(self) -> None:
        page = Utils.add_page_parameter([], 1, 1, self.URL)
        self.assertNotIn("nextPageUrl", page)
        self.assertNotIn("previousPageUrl", page)

    def test_middle_page_has_both_links_and_keeps_other_parameters(self) -> None:
        page = Utils.add_page_parameter([], 2, 4, self.URL)
        self.assertIn("page_num=3", page["nextPageUrl"])
        self.assertIn("page_num=1", page["previousPageUrl"])
        for link in (page["nextPageUrl"], page["previousPageUrl"]):
            self.assertIn("search_key=acme", link)
            self.assertIn("limit=10", link)
            self.assertEqual(link.count("page_num="), 1)

    def test_first_and_last_pages(self) -> None:
        first = Utils.add_page_parameter([], 1, 3, "http://testserver/x/?limit=5")
        self.assertIn("page_num=2", first["nextPageUrl"])
        self.assertNotIn("previousPageUrl", first)
        last = Utils.add_page_parameter([], 3, 3, self.URL)
        self.assertNotIn("nextPageUrl", last)
        self.assertIn("page_num=2", last["previousPageUrl"])


class SampleMapper(ColumnMapper):
    mapped_columns_name = {
        "company_id": "companyId",
        "display_name": "displayName",
        "owner__name": "owner.name",
        "owner__user_id": "owner.userId",
        "created_at": "createdAt",
    }


class ColumnMapperTests(SimpleTestCase):
    ROW = {
        "company_id": 7,
        "display_name": "Example Co",
        "owner__name": None,
        "owner__user_id": None,
        "created_at": datetime(2026, 1, 1, tzinfo=timezone.utc),
        "internal_only": "must not leak",
    }

    def test_maps_names_nests_dotted_names_and_drops_unmapped_columns(self) -> None:
        [mapped] = SampleMapper().mapper([self.ROW])
        self.assertEqual(mapped["companyId"], 7)
        self.assertEqual(mapped["owner"], {"name": None, "userId": None})
        self.assertNotIn("internal_only", mapped)
        self.assertNotIn("internal_only", str(mapped))

    def test_values_selection_returns_only_requested_columns_in_order(self) -> None:
        mapper = SampleMapper(columns_required=["displayName", "companyId"])
        self.assertEqual(mapper.db_columns, ["display_name", "company_id"])
        self.assertEqual(mapper.mapper([self.ROW]), [{"displayName": "Example Co", "companyId": 7}])

    def test_unknown_column_is_rejected(self) -> None:
        with self.assertRaises(ValidationErrors):
            SampleMapper(columns_required=["password"])

    def test_db_column_for_is_a_whitelist_for_sort_and_filter(self) -> None:
        self.assertEqual(SampleMapper().db_column_for("createdAt"), "created_at")
        with self.assertRaises(ValidationErrors):
            SampleMapper().db_column_for("created_at; DROP TABLE company")

    def test_values_pass_through_unchanged_and_empty_input_is_empty(self) -> None:
        [mapped] = SampleMapper(columns_required=["createdAt"]).mapper([{"created_at": Decimal("1.50")}])
        self.assertEqual(mapped, {"createdAt": Decimal("1.50")})
        self.assertEqual(SampleMapper().mapper([]), [])
