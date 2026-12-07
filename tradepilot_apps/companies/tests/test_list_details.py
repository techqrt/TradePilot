from django.db import connection
from django.test.utils import CaptureQueriesContext

from tradepilot_apps.companies.models import Company, Contact
from tradepilot_apps.companies.tests.api_base import CompaniesApiTestCase
from tradepilot_apps.scoring.models import OpportunityScore, ScoredByType, ScoringConfig
from tradepilot_apps.scoring.tests.base import even_weights

CONTACTS, COMPANIES = "companies-contact-get-all", "companies-company-get-all"


def names(response) -> list[str]:
    return [row.get("fullName") or row.get("displayName") for row in response.json()["data"]["data"]]


class ContactListDetailTests(CompaniesApiTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.company = self.make_company("Acme", country_code="GB", owner_id=self.other_sales.pk)
        self.cfo = self.make_contact(self.company, "Cara Cfo", seniority="C_LEVEL", buying_role="ECONOMIC_BUYER", department="EXECUTIVE")
        self.buyer = self.make_contact(self.company, "Ben Buyer", seniority="MANAGER", buying_role="ECONOMIC_BUYER",
                                       department="PROCUREMENT", created_by=self.other_sales, preferred_channel="EMAIL")
        self.quiet = self.make_contact(self.company, "Quinn Quiet", seniority="MANAGER", buying_role="OTHER", do_not_contact=True)

    def test_a_contact_shows_the_country_and_sales_owner_of_its_company(self) -> None:
        row = self.get(CONTACTS, company_id=self.company.pk).json()["data"]["data"][0]
        self.assertEqual((row["companyCountryCode"], row["companyOwnerName"]), ("GB", "Other Sales"))
        single = self.get("companies-contact-get", contact_id=self.cfo.pk).json()["data"]
        self.assertEqual((single["companyCountryCode"], single["companyOwnerName"]), ("GB", "Other Sales"))

    def test_a_company_with_no_country_or_owner_gives_nulls(self) -> None:
        bare = self.make_company("Bare")
        contact = self.make_contact(bare, "Nobody Known")
        row = self.get("companies-contact-get", contact_id=contact.pk).json()["data"]
        self.assertEqual((row["companyCountryCode"], row["companyOwnerName"]), (None, None))

    def test_several_filters_work_together_and_each_one_narrows(self) -> None:
        self.assertEqual(sorted(names(self.get(CONTACTS, buying_role="ECONOMIC_BUYER"))), ["Ben Buyer", "Cara Cfo"])
        self.assertEqual(names(self.get(CONTACTS, buying_role="ECONOMIC_BUYER", seniority="MANAGER")), ["Ben Buyer"])
        self.assertEqual(names(self.get(CONTACTS, buying_role="ECONOMIC_BUYER", seniority="MANAGER", department="EXECUTIVE")), [])

    def test_a_blank_filter_means_not_sent(self) -> None:
        response = self.get(CONTACTS, seniority="", buying_role="", do_not_contact="", created_by_id="", preferred_channel="")
        self.assertEqual(len(names(response)), 3)

    def test_filter_by_who_created_the_contact_and_by_do_not_contact(self) -> None:
        self.assertEqual(names(self.get(CONTACTS, created_by_id=self.other_sales.pk)), ["Ben Buyer"])
        self.assertEqual(names(self.get(CONTACTS, do_not_contact="true")), ["Quinn Quiet"])
        self.assertEqual(sorted(names(self.get(CONTACTS, do_not_contact="false"))), ["Ben Buyer", "Cara Cfo"])
        self.assertEqual(names(self.get(CONTACTS, preferred_channel="EMAIL")), ["Ben Buyer"])

    def test_a_named_filter_combines_with_the_company_and_the_search(self) -> None:
        other = self.make_company("Other Co")
        self.make_contact(other, "Ben Elsewhere", seniority="MANAGER")
        self.assertEqual(names(self.get(CONTACTS, company_id=self.company.pk, seniority="MANAGER", search_key="ben")), ["Ben Buyer"])

    def test_a_value_that_is_not_allowed_is_a_400(self) -> None:
        for query in ({"seniority": "BOSS"}, {"do_not_contact": "yes"}, {"created_by_id": "x"}, {"created_by_id": 0}, {"preferred_channel": "FAX"}):
            with self.subTest(query=query):
                self.assertEqual(self.get(CONTACTS, **query).status_code, 400)

    def test_the_worked_out_columns_cannot_be_sorted_or_filtered_on(self) -> None:
        for key in ("companyCountryCode", "companyOwnerName"):
            self.assertEqual(self.get(CONTACTS, sort_by=key).status_code, 400)
            self.assertEqual(self.get(CONTACTS, filter_key=key, filter_value="x").status_code, 400)


class CompanyListDetailTests(CompaniesApiTestCase):
    def config(self) -> ScoringConfig:
        draft = ScoringConfig.objects.create(version=1, weights=even_weights(), formula_description="Synthetic")
        return ScoringConfig.activate(draft.pk, self.admin)

    def score(self, company: Company, value: int, kind: str = ScoredByType.SYSTEM) -> None:
        config = ScoringConfig.get_active() or self.config()
        OpportunityScore.record(company_id=company.pk, config_id=config.pk, scored_by_type=kind, overall_score=value, explanation="x",
                                scored_by=self.admin if kind == ScoredByType.MANUAL else None,
                                components=[{"dimension": "COMPANY_FIT", "value": value, "rationale": "r"}])

    def rows(self, **query) -> dict:
        response = self.get(COMPANIES, **query)
        self.assertEqual(response.status_code, 200, response.content)
        return {row["displayName"]: row for row in response.json()["data"]["data"]}

    def test_the_contact_count_is_the_number_of_active_contacts(self) -> None:
        busy, empty = self.make_company("Busy"), self.make_company("Empty")
        self.make_contact(busy, "One")
        self.make_contact(busy, "Two")
        gone = self.make_contact(busy, "Three")
        Contact.remove(gone.pk)
        rows = self.rows()
        self.assertEqual((rows["Busy"]["contactCount"], rows["Empty"]["contactCount"]), (2, 0))

    def test_a_company_never_scored_has_a_null_score_and_a_manual_score_wins(self) -> None:
        scored, manual, plain = self.make_company("Scored"), self.make_company("Manual"), self.make_company("Plain")
        self.score(scored, 40)
        self.score(manual, 40)
        self.score(manual, 75, ScoredByType.MANUAL)
        self.score(manual, 30)  # a later computed score does not replace the person's
        rows = self.rows()
        self.assertEqual((rows["Scored"]["currentScore"], rows["Manual"]["currentScore"], rows["Plain"]["currentScore"]), (40, 75, None))

    def test_only_the_asked_for_columns_come_back_and_nothing_is_computed_for_the_others(self) -> None:
        company = self.make_company("Acme")
        self.make_contact(company, "One")
        response = self.get(COMPANIES, values="contactCount")
        self.assertEqual(response.json()["data"]["data"], [{"contactCount": 1}])
        response = self.get(COMPANIES, values="displayName,currentScore")
        self.assertEqual(response.json()["data"]["data"], [{"displayName": "Acme", "currentScore": None}])

    def test_the_worked_out_columns_cannot_be_sorted_or_filtered_on(self) -> None:
        self.make_company("Acme")
        for key in ("contactCount", "currentScore"):
            self.assertEqual(self.get(COMPANIES, sort_by=key).status_code, 400)
            self.assertEqual(self.get(COMPANIES, filter_key=key, filter_value="1").status_code, 400)

    def test_filter_and_sort_by_who_created_the_company(self) -> None:
        mine = self.make_company("Mine")
        theirs = Company.create("Theirs", self.other_sales.pk)
        self.assertEqual(list(self.rows(created_by_id=self.other_sales.pk)), ["Theirs"])
        self.assertEqual(list(self.rows(created_by_id=self.user.pk)), ["Mine"])
        ordered = self.get(COMPANIES, sort_by="createdById", sort_order="desc")
        self.assertEqual(names(ordered), ["Theirs", "Mine"] if theirs.created_by_id > mine.created_by_id else ["Mine", "Theirs"])
        self.assertEqual(self.get(COMPANIES, created_by_id="x").status_code, 400)
        self.assertEqual(len(self.rows(created_by_id="")), 2)

    def test_the_single_company_does_not_carry_the_list_columns(self) -> None:
        company = self.make_company("Acme")
        data = self.get("companies-company-get", company_id=company.pk).json()["data"]
        self.assertNotIn("contactCount", data)
        self.assertNotIn("currentScore", data)

    def test_the_number_of_queries_does_not_grow_with_the_companies(self) -> None:
        def count() -> int:
            with CaptureQueriesContext(connection) as queries:
                self.assertEqual(self.get(COMPANIES).status_code, 200)
            return len(queries)

        first = self.make_company("One")
        self.make_contact(first, "Person")
        self.score(first, 50)
        before = count()
        for index in range(5):
            company = self.make_company(f"More {index}")
            self.make_contact(company, f"Person {index}")
            self.score(company, 50)
        self.assertEqual(count(), before)
