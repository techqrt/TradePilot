"""Everything entered here is synthetic: no real Tanshu product or price."""

import logging

from tradepilot_apps.companies.tests.api_base import CompaniesApiTestCase
from tradepilot_apps.tanshu.models import TanshuCapability, TanshuProfile

CREATE, UPDATE, DELETE, GET, LIST = (f"tanshu-capability-{verb}" for verb in ("create", "update", "delete", "get", "get-all"))
PROFILE, SAVE = "tanshu-profile-get", "tanshu-profile-update"


class TanshuTestCase(CompaniesApiTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.sign_in_as("manager@example.com")

    def create(self, **fields):
        return self.post(CREATE, {"category": "Home textiles", "product_name": "Sample cushion cover", **fields})

    def capability(self, **fields) -> int:
        response = self.create(**fields)
        self.assertEqual(response.status_code, 201, response.content)
        return response.json()["data"]["capabilityId"]


class CapabilityWriteTests(TanshuTestCase):
    def test_a_manager_adds_one_with_every_field(self) -> None:
        data = self.create(description="  Woven covers ", materials=["Cotton", " cotton ", "", "Linen"], moq_min=100, moq_max=500,
                           price_min="2.5000", price_max=4, price_currency="usd", target_markets=["US"], certifications=["Sample cert"],
                           differentiators="d", lead_time_days=30).json()["data"]
        self.assertEqual((data["materials"], data["priceCurrency"], data["description"], data["moqMin"], data["leadTimeDays"]),
                         (["Cotton", "Linen"], "USD", "Woven covers", 100, 30))
        self.assertEqual((data["priceMin"], data["priceMax"], data["createdById"], data["createdByName"]), (2.5, 4, self.manager.pk, "Manager"))

    def test_only_a_manager_or_admin_writes_and_anyone_reads(self) -> None:
        pk = self.capability()
        self.sign_in()
        self.assertEqual(self.create().status_code, 403)
        self.assertEqual(self.put(UPDATE, {"capability_id": pk, "category": "x"}).status_code, 403)
        self.assertEqual(self.delete(DELETE, capability_id=pk).status_code, 403)
        self.assertEqual(self.put(SAVE, {"overview": "x"}).status_code, 403)
        self.assertEqual(self.get(GET, capability_id=pk).status_code, 200)
        self.assertEqual(self.get(PROFILE).status_code, 200)
        self.sign_out()
        for name in (GET, LIST, PROFILE):
            self.assertEqual(self.get(name, capability_id=pk).status_code, 401)
        self.sign_in_as("admin@example.com")
        self.assertEqual(self.create().status_code, 201)

    def test_bad_values_are_a_400_that_names_the_field(self) -> None:
        cases = (({"moq_min": 5, "moq_max": 1}, "moq_min"), ({"price_min": 9, "price_max": 1, "price_currency": "USD"}, "price_min"),
                 ({"price_min": 1}, "price_currency"), ({"moq_min": -1}, "moq_min"), ({"price_max": -1, "price_currency": "USD"}, "price_max"),
                 ({"price_currency": "DOLLARS"}, "price_currency"), ({"materials": "Cotton"}, "materials"), ({"materials": [5]}, "materials"),
                 ({"product_name": 5}, "product_name"), ({"category": "  "}, "category"), ({"lead_time_days": -2}, "lead_time_days"),
                 ({"materials": ["x"] * 51}, "materials"))
        for fields, name in cases:
            with self.subTest(fields=fields):
                response = self.create(**fields)
                self.assertEqual(response.status_code, 400, response.content)
                self.assertIn(name, self.errors(response))
        self.assertFalse(TanshuCapability.objects.exists())

    def test_an_update_is_judged_on_the_row_it_would_make(self) -> None:
        pk = self.capability(price_min=1, price_max=2, price_currency="EUR", moq_min=10)
        self.assertEqual(self.put(UPDATE, {"capability_id": pk, "price_currency": None}).status_code, 400)
        self.assertEqual(self.put(UPDATE, {"capability_id": pk, "moq_max": 5}).status_code, 400)
        cleared = self.put(UPDATE, {"capability_id": pk, "price_min": None, "price_max": None, "price_currency": None, "materials": []})
        self.assertEqual(cleared.status_code, 200, cleared.content)
        self.assertEqual((cleared.json()["data"]["priceMin"], cleared.json()["data"]["moqMin"]), (None, 10))
        self.assertEqual(self.put(UPDATE, {"capability_id": pk}).status_code, 400)
        self.assertEqual(self.put(UPDATE, {"capability_id": pk, "category": None}).status_code, 400)

    def test_delete_only_deactivates(self) -> None:
        pk = self.capability()
        self.assertEqual(self.delete(DELETE, capability_id=pk).status_code, 200)
        self.assertEqual((self.get(GET, capability_id=pk).status_code, self.delete(DELETE, capability_id=pk).status_code), (404, 404))
        self.assertEqual(self.get(LIST).json()["data"]["totalCount"], 0)
        self.assertFalse(TanshuCapability.objects.get(pk=pk).is_active)

    def test_the_log_holds_ids_and_field_names_only(self) -> None:
        with self.assertLogs(level=logging.DEBUG) as logs:
            pk = self.capability(product_name="Zzyzx product", price_min=7777, price_currency="USD")
            self.put(SAVE, {"overview": "Zzyzx overview"})
            self.put(UPDATE, {"capability_id": pk, "differentiators": "Zzyzx edge"})
        text = " ".join(logs.output)
        self.assertNotIn("Zzyzx", text)
        self.assertNotIn("7777", text)


class CapabilityListTests(TanshuTestCase):
    def names(self, **query) -> list[str]:
        response = self.get(LIST, **query)
        self.assertEqual(response.status_code, 200, response.content)
        return [row["productName"] for row in response.json()["data"]["data"]]

    def test_search_category_order_and_paging(self) -> None:
        self.capability(category="Textiles", product_name="b cushion")
        self.capability(category="Textiles", product_name="A throw", description="soft wool")
        self.capability(category="Ceramics", product_name="Vase")
        self.assertEqual(self.names(), ["Vase", "A throw", "b cushion"])
        self.assertEqual(self.names(category="textiles"), ["A throw", "b cushion"])
        self.assertEqual(self.names(search_key="WOOL"), ["A throw"])
        self.assertEqual(self.names(search_key="ceram"), ["Vase"])
        self.assertEqual(self.names(limit=1, page_num=2), ["A throw"])
        self.assertEqual(self.names(sort_by="productName", sort_order="desc")[0], "Vase")
        self.assertEqual(self.get(LIST, sort_by="isActive").status_code, 400)

    def test_values_picks_columns(self) -> None:
        pk = self.capability()
        self.assertEqual(self.get(GET, capability_id=pk, values="productName").json()["data"], {"productName": "Sample cushion cover"})


class ProfileTests(TanshuTestCase):
    def test_it_is_empty_until_saved_then_one_record_changed_in_place(self) -> None:
        empty = self.get(PROFILE).json()["data"]
        self.assertEqual((empty["companyName"], empty["targetMarkets"], empty["updatedAt"]), (None, [], None))
        first = self.put(SAVE, {"company_name": "Example Maker", "website": "https://maker.example", "target_markets": ["US", "us", "DE"]})
        self.assertEqual(first.status_code, 200, first.content)
        second = self.put(SAVE, {"overview": "We make samples."}).json()["data"]
        self.assertEqual((second["companyName"], second["overview"], second["targetMarkets"], second["updatedByName"]),
                         ("Example Maker", "We make samples.", ["US", "DE"], "Manager"))
        self.assertEqual(TanshuProfile.objects.count(), 1)
        self.assertEqual(self.put(SAVE, {"website": None, "target_markets": []}).json()["data"]["website"], None)

    def test_bad_input(self) -> None:
        for fields in ({}, {"website": "not a url"}, {"company_name": 5}, {"target_customer_types": "Retail"}):
            with self.subTest(fields=fields):
                self.assertEqual(self.put(SAVE, fields).status_code, 400)
        self.assertFalse(TanshuProfile.objects.exists())

    def test_values_picks_columns_even_before_the_first_save(self) -> None:
        self.assertEqual(self.get(PROFILE, values="overview").json()["data"], {"overview": ""})
