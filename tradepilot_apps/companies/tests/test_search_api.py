import logging

from django.db import connection
from django.test.utils import CaptureQueriesContext

from tradepilot_apps.activity_log.models import ActivityLog
from tradepilot_apps.companies.models import Company, CompanyAlias, Contact
from tradepilot_apps.companies.tests.api_base import CompaniesApiTestCase

SEARCH = "companies-search-get"


class Captured(logging.Handler):
    def __init__(self) -> None:
        super().__init__(level=logging.DEBUG)
        self.lines: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.lines.append(record.getMessage())


class SearchTestCase(CompaniesApiTestCase):
    def find(self, term: str, **query) -> dict:
        response = self.get(SEARCH, search_key=term, **query)
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()["data"]

    def company_names(self, term: str, **query) -> list[str]:
        return [row["displayName"] for row in self.find(term, **query)["companies"]["items"]]

    def contact_names(self, term: str, **query) -> list[str]:
        return [row["fullName"] for row in self.find(term, **query)["contacts"]["items"]]


class AccessAndInputTests(SearchTestCase):
    def test_a_signed_out_request_is_refused_and_any_role_may_search(self) -> None:
        for email in ("admin@example.com", "manager@example.com", "other.sales@example.com"):
            self.sign_in_as(email)
            self.assertEqual(self.get(SEARCH, search_key="ab").status_code, 200)
        self.sign_out()
        self.assertEqual(self.get(SEARCH, search_key="ab").status_code, 401)

    def test_a_term_that_is_missing_blank_or_too_short_is_a_400(self) -> None:
        for query in ({}, {"search_key": ""}, {"search_key": "a"}, {"search_key": "  a  "}, {"search_key": "   "}, {"search_key": "x" * 101}):
            with self.subTest(query=query):
                response = self.get(SEARCH, **query)
                self.assertEqual(response.status_code, 400)
                self.assertIn("search_key", self.errors(response))

    def test_the_limit_must_be_1_to_10(self) -> None:
        for limit in (0, 11, "x"):
            with self.subTest(limit=limit):
                self.assertEqual(self.get(SEARCH, search_key="ab", limit=limit).status_code, 400)

    def test_nothing_found_is_empty_groups_not_an_error(self) -> None:
        self.assertEqual(self.find("zzzz"), {"companies": {"totalCount": 0, "items": []}, "contacts": {"totalCount": 0, "items": []}})

    def test_it_only_reads(self) -> None:
        self.assertEqual(self.client.post(f"/api/v1/companies/search/get/?search_key=ab").status_code, 405)


class CompanyMatchTests(SearchTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.acme = self.make_company("Acme Trading", primary_domain="acme-trading.com", country_code="GB")
        self.make_company("Other Business")

    def test_a_company_is_found_by_name_domain_and_alias_in_any_letter_case(self) -> None:
        CompanyAlias.objects.create(company=self.acme, alias_type="BRAND", value="Sunny Side")
        for term in ("acme", "ACME tra", "acme-trading.com", "sunny side"):
            with self.subTest(term=term):
                self.assertEqual(self.company_names(term), ["Acme Trading"])

    def test_a_company_with_several_matching_aliases_is_listed_once(self) -> None:
        CompanyAlias.objects.create(company=self.acme, alias_type="BRAND", value="Acme One")
        CompanyAlias.objects.create(company=self.acme, alias_type="TRADING_NAME", value="Acme Two")
        found = self.find("acme")["companies"]
        self.assertEqual((found["totalCount"], [row["displayName"] for row in found["items"]]), (1, ["Acme Trading"]))

    def test_the_row_carries_only_the_four_fields(self) -> None:
        row = self.find("acme")["companies"]["items"][0]
        self.assertEqual(row, {"companyId": self.acme.pk, "displayName": "Acme Trading", "primaryDomain": "acme-trading.com", "countryCode": "GB"})

    def test_a_deactivated_company_is_not_found(self) -> None:
        Company.remove(self.acme.pk)
        self.assertEqual(self.company_names("acme"), [])


class ContactMatchTests(SearchTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.company = self.make_company("Acme Trading")
        self.pat = self.make_contact(self.company, "Pat Example", email="Pat.Buyer@Acme.example", job_title="Head of Sourcing")
        self.make_contact(self.company, "Sam Other", job_title="Designer")

    def test_a_contact_is_found_by_name_email_and_job_title_in_any_letter_case(self) -> None:
        for term in ("pat ex", "PAT.BUYER", "acme.example", "sourcing"):
            with self.subTest(term=term):
                self.assertEqual(self.contact_names(term), ["Pat Example"])

    def test_the_row_carries_only_the_six_fields_and_the_company_name(self) -> None:
        row = self.find("pat ex")["contacts"]["items"][0]
        self.assertEqual(row, {"contactId": self.pat.pk, "fullName": "Pat Example", "jobTitle": "Head of Sourcing",
                               "email": "pat.buyer@acme.example", "companyId": self.company.pk, "companyName": "Acme Trading"})

    def test_a_deactivated_contact_and_the_contacts_of_a_deactivated_company_are_not_found(self) -> None:
        Contact.remove(self.pat.pk)
        self.assertEqual(self.contact_names("pat ex"), [])
        sam_company = self.make_company("Gone Co")
        self.make_contact(sam_company, "Gina Gone")
        Company.remove(sam_company.pk)
        self.assertEqual(self.contact_names("gina"), [])

    def test_a_do_not_contact_person_is_still_listed_as_in_the_contact_list(self) -> None:
        self.make_contact(self.company, "Quinn Quiet", do_not_contact=True)
        self.assertEqual(self.contact_names("quinn"), ["Quinn Quiet"])

    def test_phone_is_not_searched(self) -> None:
        self.make_contact(self.company, "Phil Phone", phone="+44 7700 900123")
        self.assertEqual(self.contact_names("900123"), [])


class LimitAndOrderTests(SearchTestCase):
    def setUp(self) -> None:
        super().setUp()
        company = self.make_company("Zed Group")
        for name in ("beta widgets", "Alpha Widgets", "Gamma widgets", "delta Widgets", "Epsilon Widgets", "Zeta Widgets", "Eta Widgets"):
            self.make_company(name)
            self.make_contact(company, f"{name} person")

    def test_each_group_is_alphabetical_without_regard_to_case_and_cut_to_the_limit(self) -> None:
        found = self.find("widgets")
        self.assertEqual([row["displayName"] for row in found["companies"]["items"]],
                         ["Alpha Widgets", "beta widgets", "delta Widgets", "Epsilon Widgets", "Eta Widgets"])
        self.assertEqual((found["companies"]["totalCount"], found["contacts"]["totalCount"]), (7, 7))
        self.assertEqual([row["fullName"] for row in found["contacts"]["items"]],
                         ["Alpha Widgets person", "beta widgets person", "delta Widgets person", "Epsilon Widgets person", "Eta Widgets person"])

    def test_a_custom_limit_applies_to_both_groups_and_the_total_stays_the_full_count(self) -> None:
        found = self.find("widgets", limit=2)
        self.assertEqual((len(found["companies"]["items"]), len(found["contacts"]["items"]), found["companies"]["totalCount"]), (2, 2, 7))
        self.assertEqual(len(self.find("widgets", limit=10)["companies"]["items"]), 7)

    def test_the_number_of_queries_does_not_grow_with_the_matches(self) -> None:
        def count() -> int:
            with CaptureQueriesContext(connection) as queries:
                self.assertEqual(self.get(SEARCH, search_key="widgets", limit=10).status_code, 200)
            return len(queries)

        before = count()
        for index in range(6):
            self.make_contact(self.make_company(f"More widgets {index}"), f"widgets contact {index}")
        self.assertEqual(count(), before)


class PrivacyTests(SearchTestCase):
    def test_the_term_is_in_no_log_line_and_no_activity_row(self) -> None:
        self.make_contact(self.make_company("Acme"), "Priya Privatename", email="priya.private@acme.example")
        handler, root = Captured(), logging.getLogger()
        previous = root.level
        root.addHandler(handler)
        root.setLevel(logging.DEBUG)
        activity = ActivityLog.objects.count()
        try:
            self.find("priya.private@acme.example")
            self.find("Privatename")
            self.assertEqual(self.get(SEARCH, search_key="p").status_code, 400)
        finally:
            root.removeHandler(handler)
            root.setLevel(previous)
        text = "\n".join(handler.lines).lower()
        self.assertNotIn("priya", text)
        self.assertNotIn("privatename", text)
        self.assertEqual(ActivityLog.objects.count(), activity)
