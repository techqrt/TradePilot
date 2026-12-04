from datetime import timedelta

from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from tradepilot_apps.activity_log.models import ActivityLog
from tradepilot_apps.companies.models import Company, CompanyAlias, Contact
from tradepilot_apps.companies.tests.api_base import CompaniesApiTestCase

COMPANY_LOGGER = "tradepilot_apps.companies.views.company"
ENDPOINTS = [
    ("post", "companies-company-create"), ("put", "companies-company-update"), ("delete", "companies-company-delete"),
    ("get", "companies-company-get"), ("get", "companies-company-get-all"),
]


class CompanyAuthenticationTests(CompaniesApiTestCase):
    def test_every_endpoint_needs_a_signed_in_user(self) -> None:
        self.sign_out()
        for method, name in ENDPOINTS:
            with self.subTest(endpoint=name):
                response = getattr(self.client, method)(reverse(name))
                self.assertEqual(response.status_code, 401, response.content)
                self.assertFalse(response.json()["status"])

    def test_a_deactivated_user_is_turned_away_at_once(self) -> None:
        self.user.is_active = False
        self.user.save()
        self.assertEqual(self.get("companies-company-get-all").status_code, 401)


class CreateCompanyApiTests(CompaniesApiTestCase):
    def test_only_a_name_is_needed(self) -> None:
        with self.assertLogs(COMPANY_LOGGER, level="INFO"):
            response = self.post("companies-company-create", {"display_name": "Park Life Designs"})
        self.assertEqual(response.status_code, 201, response.content)
        body = response.json()
        self.assertEqual((body["status"], body["message"]), (True, "Company created"))
        data = body["data"]
        self.assertEqual((data["displayName"], data["entityKind"]), ("Park Life Designs", "UNRESOLVED"))
        self.assertEqual((data["createdById"], data["createdByName"]), (self.user.pk, self.user.name))
        for unknown in ("primaryDomain", "countryCode", "ownerId", "ownerName", "externalRef", "mergedIntoId", "identityConfidence"):
            self.assertIsNone(data[unknown], unknown)
        self.assertNotIn("isActive", data)
        self.assertTrue(Company.objects.get(pk=data["companyId"]).is_active)

    def test_values_are_cleaned_up(self) -> None:
        response = self.post("companies-company-create", {
            "display_name": "  Acme Home  ", "primary_domain": "https://www.Acme-Home.COM/shop", "country_code": "gb",
            "external_ref": "  crm-77 ", "entity_kind": "BRAND"})
        data = response.json()["data"]
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(
            (data["displayName"], data["primaryDomain"], data["countryCode"], data["externalRef"], data["entityKind"]),
            ("Acme Home", "acme-home.com", "GB", "crm-77", "BRAND"))

    def test_the_owner_is_a_named_user(self) -> None:
        response = self.post("companies-company-create", {"display_name": "Acme", "owner_id": self.manager.pk})
        data = response.json()["data"]
        self.assertEqual((data["ownerId"], data["ownerName"]), (self.manager.pk, "Manager"))

    def test_the_creator_is_the_signed_in_user_and_is_named_on_every_read(self) -> None:
        sent = self.post("companies-company-create", {"display_name": "Acme", "created_by_id": self.manager.pk}).json()["data"]
        self.assertEqual((sent["createdById"], sent["createdByName"]), (self.user.pk, self.user.name))  # a body value is ignored
        self.sign_in_as("manager@example.com")  # another person reads it: still the creator's name
        shown = self.get("companies-company-get", company_id=sent["companyId"]).json()["data"]
        listed = self.get("companies-company-get-all").json()["data"]["data"][0]
        for row in (shown, listed):
            self.assertEqual((row["createdById"], row["createdByName"]), (self.user.pk, self.user.name))
        trimmed = self.get("companies-company-get-all", values="companyId,createdByName").json()["data"]["data"][0]
        self.assertEqual(set(trimmed), {"companyId", "createdByName"})

    def test_the_owner_must_be_an_active_user(self) -> None:
        self.other_sales.is_active = False
        self.other_sales.save()
        for owner_id in (999999, self.other_sales.pk):
            with self.subTest(owner_id=owner_id):
                response = self.post("companies-company-create", {"display_name": "Acme", "owner_id": owner_id})
                self.assertEqual(response.status_code, 400, response.content)
                self.assertIn("owner_id", self.errors(response))
        self.assertFalse(Company.objects.exists())

    def test_bad_input_is_a_400_that_names_the_field(self) -> None:
        cases = [
            ({}, "display_name"), ({"display_name": "   "}, "display_name"), ({"display_name": "x" * 256}, "display_name"),
            ({"display_name": "A", "primary_domain": "not a domain"}, "primary_domain"),
            ({"display_name": "A", "country_code": "GBR"}, "country_code"),
            ({"display_name": "A", "country_code": "1A"}, "country_code"),
            ({"display_name": "A", "entity_kind": "PROSPECT"}, "entity_kind"),
            ({"display_name": "A", "owner_id": 0}, "owner_id"),
            ({"display_name": "A", "owner_id": "me"}, "owner_id"),
        ]
        for payload, field in cases:
            with self.subTest(payload=payload):
                response = self.post("companies-company-create", payload)
                self.assertEqual(response.status_code, 400, response.content)
                self.assertFalse(response.json()["status"])
                self.assertIn(field, self.errors(response))
        self.assertFalse(Company.objects.exists())

    def test_the_error_for_a_wrong_kind_lists_what_is_allowed(self) -> None:
        response = self.post("companies-company-create", {"display_name": "A", "entity_kind": "PROSPECT"})
        self.assertIn("UNRESOLVED", self.errors(response))

    def test_system_owned_fields_cannot_be_set_by_a_client(self) -> None:
        other = self.make_company("Other")
        response = self.post("companies-company-create", {
            "display_name": "Acme", "identity_confidence": 99, "merged_into_id": other.pk, "created_by_id": self.manager.pk,
            "identity_resolved_at": "2026-01-01T00:00:00Z", "is_active": False})
        self.assertEqual(response.status_code, 201, response.content)
        company = Company.objects.get(pk=response.json()["data"]["companyId"])
        self.assertEqual((company.identity_confidence, company.identity_resolved_at, company.merged_into), (None, None, None))
        self.assertEqual(company.created_by_id, self.user.pk)
        self.assertTrue(company.is_active)

    def test_the_log_carries_ids_and_never_the_name(self) -> None:
        with self.assertLogs(COMPANY_LOGGER, level="INFO") as logs:
            self.post("companies-company-create", {"display_name": "Very Private Prospect Ltd", "primary_domain": "private.example"})
        text = " ".join(logs.output)
        self.assertIn("company_id=", text)
        self.assertNotIn("Very Private", text)
        self.assertNotIn("private.example", text)

    def test_the_creation_is_in_the_activity_log_with_names_only(self) -> None:
        response = self.post("companies-company-create", {"display_name": "Very Private Prospect Ltd"})
        entry = ActivityLog.objects.get(model="Company", action="Create")
        self.assertEqual((entry.user_id, entry.method, entry.end_point), (self.user.pk, "POST", "/api/v1/companies/company/create/"))
        self.assertEqual(entry.details["id"], response.json()["data"]["companyId"])
        self.assertNotIn("Very Private", str(entry.details))


class GetCompanyApiTests(CompaniesApiTestCase):
    def test_a_company_is_returned_in_camel_case(self) -> None:
        company = self.make_company("Acme", primary_domain="acme.com", country_code="GB", owner_id=self.manager.pk)
        response = self.get("companies-company-get", company_id=company.pk)
        self.assertEqual(response.status_code, 200, response.content)
        data = response.json()["data"]
        self.assertEqual((data["companyId"], data["displayName"], data["primaryDomain"]), (company.pk, "Acme", "acme.com"))
        self.assertEqual((data["countryCode"], data["ownerName"]), ("GB", "Manager"))
        self.assertEqual(response.json()["message"], "Company fetched")

    def test_values_selects_the_fields(self) -> None:
        company = self.make_company("Acme", country_code="GB")
        response = self.get("companies-company-get", company_id=company.pk, values="displayName,countryCode")
        self.assertEqual(response.json()["data"], {"displayName": "Acme", "countryCode": "GB"})

    def test_an_unknown_or_malformed_field_name_is_refused(self) -> None:
        company = self.make_company()
        for values in ("isActive", "password", "display_name", "displayName;drop"):
            with self.subTest(values=values):
                self.assertEqual(self.get("companies-company-get", company_id=company.pk, values=values).status_code, 400)

    def test_an_unknown_or_deactivated_company_is_a_404(self) -> None:
        gone = self.make_company("Gone")
        Company.remove(gone.pk)
        for company_id in (999999, gone.pk):
            with self.subTest(company_id=company_id):
                response = self.get("companies-company-get", company_id=company_id)
                self.assertEqual(response.status_code, 404, response.content)
                self.assertEqual(response.json()["message"], "Company not found")

    def test_the_id_is_required_and_must_be_a_positive_number(self) -> None:
        for params in ({}, {"company_id": "abc"}, {"company_id": 0}, {"company_id": -3}):
            with self.subTest(params=params):
                self.assertEqual(self.get("companies-company-get", **params).status_code, 400)


class ListCompaniesApiTests(CompaniesApiTestCase):
    def names(self, response) -> list[str]:
        return [row["displayName"] for row in response.json()["data"]["data"]]

    def test_an_empty_list_is_one_empty_page(self) -> None:
        response = self.get("companies-company-get-all")
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["data"], {"data": [], "presentPage": 1, "totalPage": 1, "totalCount": 0})

    def test_companies_come_back_by_name_with_paging(self) -> None:
        for name in ("Charlie", "alpha", "Bravo", "Delta", "Echo"):
            self.make_company(name)
        first = self.get("companies-company-get-all", limit=2)
        data = first.json()["data"]
        self.assertEqual(self.names(first), ["alpha", "Bravo"])
        self.assertEqual((data["presentPage"], data["totalPage"], data["totalCount"]), (1, 3, 5))
        self.assertIn("page_num=2", data["nextPageUrl"])
        self.assertNotIn("previousPageUrl", data)
        middle = self.get("companies-company-get-all", limit=2, page_num=2)
        self.assertEqual(self.names(middle), ["Charlie", "Delta"])
        self.assertIn("page_num=1", middle.json()["data"]["previousPageUrl"])
        last = self.get("companies-company-get-all", limit=2, page_num=3)
        self.assertEqual(self.names(last), ["Echo"])
        self.assertNotIn("nextPageUrl", last.json()["data"])

    def test_a_page_beyond_the_last_is_a_400(self) -> None:
        self.make_company()
        response = self.get("companies-company-get-all", page_num=2)
        self.assertEqual(response.status_code, 400, response.content)
        self.assertIn("page_num", self.errors(response))

    def test_paging_limits(self) -> None:
        for params in ({"limit": 0}, {"limit": 101}, {"page_num": 0}, {"page_num": "x"}, {"limit": "x"}):
            with self.subTest(params=params):
                self.assertEqual(self.get("companies-company-get-all", **params).status_code, 400)

    def test_search_finds_names_domains_and_aliases_in_any_letter_case(self) -> None:
        park = self.make_company("Park Life Designs", primary_domain="parklife.example")
        self.make_company("Other Retail")
        CompanyAlias.objects.create(company=self.make_company("Acme Holdings"), alias_type="BRAND", value="Sunny Side")
        for term, expected in (("PARK life", ["Park Life Designs"]), ("parklife.example", ["Park Life Designs"]),
                               ("https://www.ParkLife.example/", ["Park Life Designs"]), ("sunny", ["Acme Holdings"]),
                               ("retail", ["Other Retail"]), ("nothing like this", [])):
            with self.subTest(term=term):
                self.assertEqual(self.names(self.get("companies-company-get-all", search_key=term)), expected)
        self.assertEqual(len(self.names(self.get("companies-company-get-all", search_key="  "))), 3)
        self.assertTrue(park.pk)

    def test_named_filters_combine(self) -> None:
        self.make_company("UK Brand", country_code="GB", entity_kind="BRAND", owner_id=self.manager.pk)
        self.make_company("UK Company", country_code="GB", entity_kind="COMPANY", owner_id=self.user.pk)
        self.make_company("US Brand", country_code="US", entity_kind="BRAND", owner_id=self.manager.pk)
        cases = [({"country_code": "gb"}, ["UK Brand", "UK Company"]), ({"entity_kind": "BRAND"}, ["UK Brand", "US Brand"]),
                 ({"owner_id": self.manager.pk}, ["UK Brand", "US Brand"]),
                 ({"country_code": "GB", "entity_kind": "BRAND", "owner_id": self.manager.pk}, ["UK Brand"]),
                 ({"country_code": "", "entity_kind": "", "owner_id": ""}, ["UK Brand", "UK Company", "US Brand"])]
        for params, expected in cases:
            with self.subTest(params=params):
                self.assertEqual(self.names(self.get("companies-company-get-all", **params)), expected)

    def test_bad_named_filters_are_refused(self) -> None:
        for params in ({"country_code": "GBR"}, {"entity_kind": "PROSPECT"}, {"owner_id": "me"}, {"owner_id": 0}):
            with self.subTest(params=params):
                self.assertEqual(self.get("companies-company-get-all", **params).status_code, 400)

    def test_the_common_filter_uses_response_field_names(self) -> None:
        self.make_company("UK", country_code="GB")
        self.make_company("US", country_code="US")
        response = self.get("companies-company-get-all", filter_key="countryCode", filter_value="US")
        self.assertEqual(self.names(response), ["US"])

    def test_filtering_on_an_unknown_or_hidden_field_is_refused(self) -> None:
        gone = self.make_company("Gone")
        Company.remove(gone.pk)
        for key in ("isActive", "is_active", "ownerName", "createdByName", "password", "displayName"):
            with self.subTest(key=key):
                self.assertEqual(
                    self.get("companies-company-get-all", filter_key=key, filter_value="false").status_code, 400)

    def test_sorting_uses_response_field_names(self) -> None:
        for name, country in (("B", "US"), ("C", "GB"), ("A", "IN")):
            self.make_company(name, country_code=country)
        self.assertEqual(self.names(self.get("companies-company-get-all", sort_by="displayName", sort_order="desc")), ["C", "B", "A"])
        self.assertEqual(self.names(self.get("companies-company-get-all", sort_by="countryCode")), ["C", "A", "B"])
        for sort_by in ("password", "is_active", "ownerName", "createdByName", "nope"):
            with self.subTest(sort_by=sort_by):
                self.assertEqual(self.get("companies-company-get-all", sort_by=sort_by).status_code, 400)
        self.assertEqual(self.get("companies-company-get-all", sort_order="sideways").status_code, 400)

    def test_values_trims_each_row(self) -> None:
        self.make_company("Acme", country_code="GB")
        response = self.get("companies-company-get-all", values="companyId,displayName")
        self.assertEqual(list(response.json()["data"]["data"][0]), ["companyId", "displayName"])
        self.assertEqual(self.get("companies-company-get-all", values="nope").status_code, 400)

    def test_deactivated_companies_are_never_listed(self) -> None:
        self.make_company("Kept")
        Company.remove(self.make_company("Gone").pk)
        response = self.get("companies-company-get-all")
        self.assertEqual((self.names(response), response.json()["data"]["totalCount"]), (["Kept"], 1))

    def test_creation_dates_bound_the_list(self) -> None:
        self.make_company("Today")
        today = timezone.now().strftime("%d-%m-%y")
        yesterday = (timezone.now() - timedelta(days=1)).strftime("%d-%m-%y")
        tomorrow = (timezone.now() + timedelta(days=1)).strftime("%d-%m-%y")
        self.assertEqual(self.names(self.get("companies-company-get-all", from_date=today)), ["Today"])
        self.assertEqual(self.names(self.get("companies-company-get-all", to_date=yesterday)), [])
        self.assertEqual(self.names(self.get("companies-company-get-all", from_date=tomorrow)), [])
        self.assertEqual(self.get("companies-company-get-all", from_date=tomorrow, to_date=yesterday).status_code, 400)
        self.assertEqual(self.get("companies-company-get-all", from_date="2026-01-01").status_code, 400)

    def test_the_number_of_queries_does_not_grow_with_the_rows(self) -> None:
        for number in range(3):
            self.make_company(f"Small {number}", owner_id=self.manager.pk)
        with CaptureQueriesContext(connection) as small:
            self.get("companies-company-get-all")
        for number in range(12):
            self.make_company(f"Large {number}", owner_id=self.manager.pk)
        with CaptureQueriesContext(connection) as large:
            self.get("companies-company-get-all", limit=50)
        self.assertEqual(len(small), len(large))

    def test_no_secret_or_hidden_column_ever_appears(self) -> None:
        self.make_company("Acme", owner_id=self.manager.pk)
        text = self.get("companies-company-get-all").content.decode().lower()
        for hidden in ("password", "manager@example.com", "isactive", "is_active", "normalized"):
            self.assertNotIn(hidden, text)


class UpdateCompanyApiTests(CompaniesApiTestCase):
    def update(self, company: Company, **fields):
        return self.put("companies-company-update", {"company_id": company.pk, **fields})

    def test_only_the_sent_fields_change(self) -> None:
        company = self.make_company("Acme", primary_domain="acme.com", country_code="GB")
        before = Company.objects.get(pk=company.pk).updated_at
        with self.assertLogs(COMPANY_LOGGER, level="INFO") as logs:
            response = self.update(company, display_name="Acme Home", entity_kind="COMPANY")
        self.assertEqual(response.status_code, 200, response.content)
        data = response.json()["data"]
        self.assertEqual((data["displayName"], data["entityKind"], data["primaryDomain"], data["countryCode"]),
                         ("Acme Home", "COMPANY", "acme.com", "GB"))
        self.assertGreater(Company.objects.get(pk=company.pk).updated_at, before)
        self.assertIn("display_name", " ".join(logs.output))
        self.assertNotIn("Acme", " ".join(logs.output))

    def test_a_field_sent_as_null_or_blank_is_cleared(self) -> None:
        company = self.make_company("Acme", primary_domain="acme.com", country_code="GB", owner_id=self.manager.pk, external_ref="x")
        data = self.update(company, primary_domain=None, country_code="", owner_id=None, external_ref=None).json()["data"]
        for cleared in ("primaryDomain", "countryCode", "ownerId", "ownerName", "externalRef"):
            self.assertIsNone(data[cleared], cleared)
        self.assertEqual(data["displayName"], "Acme")

    def test_the_name_cannot_be_cleared(self) -> None:
        company = self.make_company("Acme")
        for name in (None, "", "   "):
            with self.subTest(name=name):
                response = self.update(company, display_name=name)
                self.assertEqual(response.status_code, 400, response.content)
                self.assertIn("display_name", self.errors(response))
        self.assertEqual(Company.objects.get(pk=company.pk).display_name, "Acme")

    def test_an_update_that_changes_nothing_is_refused(self) -> None:
        response = self.update(self.make_company())
        self.assertEqual(response.status_code, 400, response.content)
        self.assertIn("at least one field", self.errors(response))

    def test_input_is_checked_like_on_create(self) -> None:
        company = self.make_company()
        for fields in ({"primary_domain": "not a domain"}, {"country_code": "GBR"}, {"entity_kind": "NOPE"}, {"owner_id": 999999}):
            with self.subTest(fields=fields):
                self.assertEqual(self.update(company, **fields).status_code, 400)

    def test_system_owned_fields_are_ignored(self) -> None:
        company = self.make_company("Acme")
        other = self.make_company("Other")
        response = self.update(company, display_name="Acme 2", identity_confidence=99, merged_into_id=other.pk,
                               created_by_id=self.manager.pk, is_active=False)
        self.assertEqual(response.status_code, 200, response.content)
        company.refresh_from_db()
        self.assertEqual((company.identity_confidence, company.merged_into, company.created_by_id, company.is_active),
                         (None, None, self.user.pk, True))

    def test_an_unknown_or_deactivated_company_is_a_404(self) -> None:
        gone = self.make_company("Gone")
        Company.remove(gone.pk)
        self.assertEqual(self.put("companies-company-update", {"company_id": 999999, "display_name": "x"}).status_code, 404)
        self.assertEqual(self.update(gone, display_name="x").status_code, 404)

    def test_only_the_creator_the_sales_owner_a_manager_or_an_admin_can_update(self) -> None:
        company = self.make_company("Acme")  # created by self.user
        self.sign_in_as("other.sales@example.com")
        response = self.update(company, display_name="Renamed")
        self.assertEqual(response.status_code, 403, response.content)
        self.assertFalse(response.json()["status"])
        self.assertEqual(Company.objects.get(pk=company.pk).display_name, "Acme")
        for email in ("manager@example.com", "admin@example.com", "sales@example.com"):
            with self.subTest(email=email):
                self.sign_in_as(email)
                self.assertEqual(self.update(company, display_name=f"By {email}").status_code, 200)

    def test_the_sales_owner_can_update_a_company_someone_else_created(self) -> None:
        company = self.make_company("Acme", owner_id=self.other_sales.pk)
        self.sign_in_as("other.sales@example.com")
        self.assertEqual(self.update(company, display_name="Renamed by the owner").status_code, 200)

    def test_being_removed_as_owner_ends_the_right_to_edit(self) -> None:
        company = self.make_company("Acme", owner_id=self.other_sales.pk)
        self.sign_in_as("other.sales@example.com")
        self.assertEqual(self.update(company, owner_id=None).status_code, 200)
        self.assertEqual(self.update(company, display_name="Again").status_code, 403)

    def test_a_stranger_cannot_hand_a_company_to_someone_else_or_probe_owners(self) -> None:
        company = self.make_company("Acme")
        self.sign_in_as("other.sales@example.com")
        self.assertEqual(self.update(company, owner_id=self.other_sales.pk).status_code, 403)
        self.assertEqual(self.update(company, owner_id=999999).status_code, 403)  # no hint whether an id exists
        self.assertIsNone(Company.objects.get(pk=company.pk).owner_id)

    def test_a_missing_company_is_a_404_for_everyone(self) -> None:
        self.sign_in_as("other.sales@example.com")
        self.assertEqual(self.put("companies-company-update", {"company_id": 999999, "display_name": "x"}).status_code, 404)

    def test_the_change_is_in_the_activity_log_by_field_name(self) -> None:
        company = self.make_company("Acme")
        self.update(company, display_name="Secret New Name")
        entry = ActivityLog.objects.get(model="Company", action="Update")
        self.assertEqual((entry.user_id, entry.method), (self.user.pk, "PUT"))
        self.assertIn("display_name", entry.details["fields"])
        self.assertNotIn("Secret New Name", str(entry.details))


class DeleteCompanyApiTests(CompaniesApiTestCase):
    def test_a_manager_or_admin_deactivates_a_company(self) -> None:
        for email in ("manager@example.com", "admin@example.com"):
            with self.subTest(email=email):
                company = self.make_company(f"Gone by {email}")
                self.sign_in_as(email)
                with self.assertLogs(COMPANY_LOGGER, level="INFO"):
                    response = self.delete("companies-company-delete", company_id=company.pk)
                self.assertEqual(response.status_code, 200, response.content)
                self.assertEqual(response.json(), {"status": True, "message": "Company deleted",
                                                   "data": {"hiddenContacts": 0, "hiddenDoNotContact": 0, "hiddenFollowUps": 0}})
                self.assertFalse(Company.objects.get(pk=company.pk).is_active)  # kept for the records that point at it
                self.assertEqual(self.get("companies-company-get", company_id=company.pk).status_code, 404)

    def test_a_sales_user_cannot_delete(self) -> None:
        company = self.make_company()
        response = self.delete("companies-company-delete", company_id=company.pk)
        self.assertEqual(response.status_code, 403, response.content)
        self.assertTrue(Company.objects.get(pk=company.pk).is_active)

    def test_deleting_twice_or_deleting_nothing(self) -> None:
        company = self.make_company()
        self.sign_in_as("manager@example.com")
        self.assertEqual(self.delete("companies-company-delete", company_id=company.pk).status_code, 200)
        self.assertEqual(self.delete("companies-company-delete", company_id=company.pk).status_code, 404)
        self.assertEqual(self.delete("companies-company-delete", company_id=999999).status_code, 404)
        self.assertEqual(self.delete("companies-company-delete").status_code, 400)

    def test_an_id_in_the_body_is_not_read(self) -> None:
        company = self.make_company()
        self.sign_in_as("manager@example.com")
        response = self.client.delete(reverse("companies-company-delete"), {"company_id": company.pk}, format="json")
        self.assertEqual(response.status_code, 400, response.content)
        self.assertTrue(Company.objects.get(pk=company.pk).is_active)

    def test_the_companys_contacts_and_listing_disappear_with_it(self) -> None:
        company = self.make_company()
        contact = self.make_contact(company)
        kept = self.make_company("Kept")
        self.sign_in_as("manager@example.com")
        self.delete("companies-company-delete", company_id=company.pk)
        self.assertEqual(self.get("companies-contact-get", contact_id=contact.pk).status_code, 404)
        self.assertEqual(self.get("companies-contact-get-all", company_id=company.pk).status_code, 404)
        self.assertEqual(self.get("companies-contact-get-all").json()["data"]["totalCount"], 0)
        self.assertTrue(Contact.objects.get(pk=contact.pk).is_active)  # nothing was deleted, only hidden
        self.assertEqual([r["displayName"] for r in self.get("companies-company-get-all").json()["data"]["data"]], [kept.display_name])
