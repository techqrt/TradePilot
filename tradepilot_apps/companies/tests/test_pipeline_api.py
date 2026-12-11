from dataclasses import replace
from unittest import mock

from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from tradepilot.config import Configurations, configurations
from tradepilot_apps.common.models import ComplianceStatus, SourceType
from tradepilot_apps.companies.models import Company, Contact
from tradepilot_apps.companies.services import pipeline as pipeline_service
from tradepilot_apps.dictionary.models import DataType, OwnerType
from tradepilot_apps.evidence.models import EvidenceClaim, Source
from tradepilot_apps.evidence.services import sales_rules
from tradepilot_apps.evidence.services.evidence_intake import EvidenceIntake
from tradepilot_apps.evidence.services.profile_service import ProfileService
from tradepilot_apps.evidence.tests.api_base import EvidenceApiTestCase
from tradepilot_apps.evidence.tests.factories import make_definition
from tradepilot_apps.scoring.models import OpportunityScore, ScoredByType, ScoringConfig
from tradepilot_apps.scoring.tests.base import even_weights

LIST, SUMMARY, SAVE = "companies-pipeline-get-all", "companies-pipeline-summary-get", "evidence-profile-field-update"


class PipelineTestCase(EvidenceApiTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        sales = {"owner_type": OwnerType.SALES, "module": "INTERNAL_RELATIONSHIP"}
        cls.defs = {
            sales_rules.STAGE_KEY: cls.stage,
            sales_rules.VALUE_KEY: make_definition(sales_rules.VALUE_KEY, data_type=DataType.DECIMAL, **sales),
            sales_rules.PROBABILITY_KEY: make_definition(sales_rules.PROBABILITY_KEY, data_type=DataType.NUMBER, **sales),
            sales_rules.FIRST_ORDER_KEY: make_definition(sales_rules.FIRST_ORDER_KEY, data_type=DataType.DECIMAL, **sales),
            "internal.expected_order_date": make_definition("internal.expected_order_date", data_type=DataType.DATE, **sales),
            "internal.po_status": make_definition("internal.po_status", **sales),
            "internal.customer_status": make_definition("internal.customer_status", **sales),
            "product.primary_product_category": make_definition("product.primary_product_category", owner_type=OwnerType.RESEARCH),
            "company.business_model": cls.model_field,
        }

    def setUp(self) -> None:
        super().setUp()
        self.sign_in_as("admin@example.com")

    def company_(self, name: str, **fields) -> Company:
        return Company.create(name, self.admin.pk, **fields)

    def old(self, company: Company, key: str, value) -> None:
        """A value as it is stored, bypassing the API rules (what was saved before them)."""
        ProfileService.set_value(company, self.defs[key], value, actor=self.admin)

    def save(self, company: Company, key: str, value):
        return self.put(SAVE, {"company_id": company.pk, "field_key": key, "value": value})

    def rows(self, **query) -> list[dict]:
        response = self.get(LIST, **query)
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()["data"]["data"]

    def row(self, company: Company) -> dict:
        return next(r for r in self.rows(limit=100) if r["companyId"] == company.pk)

    def summary(self, **query) -> dict:
        response = self.get(SUMMARY, **query)
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()["data"]


class SavingRuleTests(PipelineTestCase):
    def test_a_stage_from_the_list_is_saved_as_the_list_spells_it(self) -> None:
        company = self.company_("A")
        for given, stored in (("won", "Won"), (" NEGOTIATION ", "Negotiation"), ("Lost", "Lost")):
            response = self.save(company, sales_rules.STAGE_KEY, given)
            self.assertEqual((response.status_code, response.json()["data"]["value"]), (200, stored))

    def test_values_outside_the_rules_are_refused_and_nothing_is_stored(self) -> None:
        company = self.company_("A")
        cases = ((sales_rules.STAGE_KEY, "banana"), (sales_rules.STAGE_KEY, "Sample sent"), (sales_rules.PROBABILITY_KEY, 500),
                 (sales_rules.PROBABILITY_KEY, -1), (sales_rules.VALUE_KEY, "-10"), (sales_rules.VALUE_KEY, "1000000000000"),
                 (sales_rules.VALUE_KEY, "10.005"), (sales_rules.FIRST_ORDER_KEY, -5))
        for key, value in cases:
            with self.subTest(key=key, value=value):
                response = self.save(company, key, value)
                self.assertEqual(response.status_code, 400, response.content)
        self.assertFalse(EvidenceClaim.objects.filter(company=company).exists())

    def test_a_refusal_names_the_field_and_says_what_is_allowed(self) -> None:
        company = self.company_("A")
        for key, value, words in ((sales_rules.STAGE_KEY, "banana", "Negotiation, Won, Lost"),
                                  (sales_rules.PROBABILITY_KEY, 500, "0 and 100"), (sales_rules.VALUE_KEY, "-10", "decimal")):
            with self.subTest(key=key):
                errors = str(self.save(company, key, value).json()["error"])
                self.assertIn(key, errors)
                self.assertIn(words, errors)

    def test_the_edges_are_allowed(self) -> None:
        company = self.company_("A")
        for key, value in ((sales_rules.PROBABILITY_KEY, 0), (sales_rules.PROBABILITY_KEY, 100), (sales_rules.PROBABILITY_KEY, 50.5),
                           (sales_rules.VALUE_KEY, "0"), (sales_rules.VALUE_KEY, "999999999999.99"), (sales_rules.VALUE_KEY, "10.500")):
            with self.subTest(key=key, value=value):
                self.assertEqual(self.save(company, key, value).status_code, 200)

    def test_a_value_of_the_wrong_type_is_still_a_400(self) -> None:
        company = self.company_("A")
        for key, value in ((sales_rules.STAGE_KEY, 5), (sales_rules.VALUE_KEY, "lots"), (sales_rules.PROBABILITY_KEY, "high")):
            self.assertEqual(self.save(company, key, value).status_code, 400)


class ListTests(PipelineTestCase):
    def full(self) -> Company:
        company = self.company_("Full Co", country_code="DE", owner_id=self.manager.pk, primary_domain="full.example")
        for key, value in ((sales_rules.STAGE_KEY, "Qualified"), (sales_rules.VALUE_KEY, "1000.10"), (sales_rules.PROBABILITY_KEY, 25),
                           ("internal.expected_order_date", "2027-03-01"), ("internal.po_status", "Sent"), ("internal.customer_status", "Prospect")):
            self.assertEqual(self.save(company, key, value).status_code, 200)
        self.research(self.defs["product.primary_product_category"], "Furniture", company=company)
        Contact.create(company.pk, "One Person", self.admin.pk)
        gone = Contact.create(company.pk, "Gone Person", self.admin.pk)
        Contact.remove(gone.pk)
        return company

    def test_one_row_holds_everything_about_the_company(self) -> None:
        row = self.row(self.full())
        expected = {"displayName": "Full Co", "countryCode": "DE", "ownerName": "Manager", "primaryDomain": "full.example",
                    "contactCount": 1, "stage": "Qualified", "stageRecognised": True, "opportunityValue": 1000.1, "probability": 25.0,
                    "weightedValue": 250.03, "currency": configurations.pipeline_currency, "expectedOrderDate": "2027-03-01", "poStatus": "Sent",
                    "customerStatus": "Prospect", "primaryProductCategory": "Furniture", "primaryProductCategoryStatus": "UNVERIFIED",
                    "businessModel": None, "latestScore": None}
        self.assertEqual({key: row[key] for key in expected}, expected)

    def test_a_company_with_nothing_has_nulls_not_zeros(self) -> None:
        row = self.row(self.company_("Empty"))
        for key in ("stage", "stageRecognised", "opportunityValue", "probability", "weightedValue", "expectedOrderDate", "latestScore", "ownerName"):
            self.assertIsNone(row[key], key)
        self.assertEqual(row["contactCount"], 0)

    def test_the_latest_score_is_shown(self) -> None:
        company = self.company_("Scored")
        draft = ScoringConfig.objects.create(version=1, weights=even_weights(), formula_description="Synthetic")
        config = ScoringConfig.activate(draft.pk, self.admin)
        for value in (40, 70):
            OpportunityScore.record(company_id=company.pk, config_id=config.pk, scored_by_type=ScoredByType.SYSTEM, overall_score=value,
                                    priority_tier="HIGH", explanation="x", components=[{"dimension": "COMPANY_FIT", "value": value, "rationale": "r"}])
        row = self.row(company)
        self.assertEqual((row["latestScore"], row["priorityTier"], row["scoreConfigVersion"]), (70, "HIGH", 1))

    def test_a_value_resting_only_on_a_restricted_source_is_unknown(self) -> None:
        company = self.company_("Hidden")
        source = Source.objects.create(source_type=SourceType.NEWS_PRESS, url="https://r.example", title="t", compliance_status=ComplianceStatus.RESTRICTED)
        EvidenceIntake.add_claim(company=company, definition=self.defs["product.primary_product_category"], value="Secret goods",
                                 source_type=SourceType.NEWS_PRESS, source=source, supporting_evidence="q")
        self.assertIsNone(self.row(company)["primaryProductCategory"])

    def test_old_values_are_shown_but_never_calculated_with(self) -> None:
        company = self.company_("Old")
        for key, value in ((sales_rules.STAGE_KEY, "Sample sent"), (sales_rules.VALUE_KEY, "1000000000000000"), (sales_rules.PROBABILITY_KEY, 40)):
            self.old(company, key, value)
        row = self.row(company)
        self.assertEqual((row["stage"], row["stageRecognised"], row["opportunityValue"], row["weightedValue"]), ("Sample sent", False, 1e15, None))
        data = self.summary()
        self.assertEqual((data["unrecognised"]["count"], data["unrecognised"]["totalValue"]), (1, None))

    def make_three(self):
        alpha = self.company_("alpha", country_code="DE", owner_id=self.manager.pk)
        bravo = self.company_("Bravo", country_code="DE")
        charlie = self.company_("Charlie", country_code="US", owner_id=self.manager.pk)
        Company.remove(self.company.pk)
        for company, stage, value in ((alpha, "Won", "100"), (bravo, "Contacted", None), (charlie, "Won", "900")):
            self.save(company, sales_rules.STAGE_KEY, stage)
            if value:
                self.save(company, sales_rules.VALUE_KEY, value)
        return alpha, bravo, charlie

    def names(self, **query) -> list[str]:
        return [row["displayName"] for row in self.rows(**query)]

    def test_filters_combine(self) -> None:
        self.make_three()
        self.assertEqual(self.names(stage="Won"), ["alpha", "Charlie"])
        self.assertEqual(self.names(stage="Won", country_code="de"), ["alpha"])
        self.assertEqual(self.names(owner_id=self.manager.pk, country_code="US"), ["Charlie"])
        self.assertEqual(self.names(search_key="brav"), ["Bravo"])
        self.company_("Nothing")
        self.assertEqual(self.names(stage="NONE"), ["Nothing"])
        self.assertEqual(self.names(stage="", owner_id="", country_code=""), ["alpha", "Bravo", "Charlie", "Nothing"])

    def test_sorting_puts_unknown_values_last_both_ways(self) -> None:
        self.make_three()
        self.assertEqual(self.names(sort_by="opportunityValue"), ["alpha", "Charlie", "Bravo"])
        self.assertEqual(self.names(sort_by="opportunityValue", sort_order="desc"), ["Charlie", "alpha", "Bravo"])
        self.assertEqual(self.names(sort_by="displayName", sort_order="desc"), ["Charlie", "Bravo", "alpha"])

    def test_paging_and_values(self) -> None:
        self.make_three()
        response = self.get(LIST, limit=2, page_num=2, values="displayName,stage")
        data = response.json()["data"]
        self.assertEqual((data["data"], data["totalCount"], data["totalPage"]), ([{"displayName": "Charlie", "stage": "Won"}], 3, 2))

    def test_deleted_companies_are_gone(self) -> None:
        alpha, *_ = self.make_three()
        Company.remove(alpha.pk)
        self.assertEqual(self.names(), ["Bravo", "Charlie"])
        self.assertEqual(self.summary()["totalCompanies"], 2)

    def test_bad_parameters(self) -> None:
        for query in ({"stage": "banana"}, {"sort_by": "poStatus"}, {"sort_by": "password"}, {"filter_key": "stage", "filter_value": "Won"},
                      {"owner_id": "x"}, {"country_code": "DEU"}, {"values": "secret"}):
            with self.subTest(query=query):
                self.assertEqual(self.get(LIST, **query).status_code, 400)

    def test_the_number_of_queries_does_not_grow_with_the_companies(self) -> None:
        self.full()
        with CaptureQueriesContext(connection) as before:
            pipeline_service.Pipeline.rows()
        for number in range(5):
            self.save(self.company_(f"More {number}"), sales_rules.STAGE_KEY, "Won")
        with CaptureQueriesContext(connection) as after:
            pipeline_service.Pipeline.rows()
        self.assertEqual(len(after), len(before))

    def test_it_needs_a_signed_in_person_and_any_role_may_read(self) -> None:
        self.sign_in()
        self.assertEqual((self.get(LIST).status_code, self.get(SUMMARY).status_code), (200, 200))
        self.sign_out()
        self.assertEqual((self.get(LIST).status_code, self.get(SUMMARY).status_code), (401, 401))
        self.assertEqual(self.client.post(reverse(LIST), {}, format="json").status_code, 401)


class SummaryTests(PipelineTestCase):
    def test_totals_per_stage_with_unknowns_left_null(self) -> None:
        Company.remove(self.company.pk)
        one, two, three = self.company_("One"), self.company_("Two"), self.company_("Three")
        self.company_("No Stage")
        for company, stage, value, chance in ((one, "Won", "100.10", 50), (two, "Won", "200", None), (three, "Research", None, 10)):
            self.save(company, sales_rules.STAGE_KEY, stage)
            if value:
                self.save(company, sales_rules.VALUE_KEY, value)
            if chance is not None:
                self.save(company, sales_rules.PROBABILITY_KEY, chance)
        data = self.summary()
        stages = {entry["stage"]: entry for entry in data["stages"]}
        self.assertEqual([entry["stage"] for entry in data["stages"]], list(sales_rules.PIPELINE_STAGES))
        self.assertEqual(stages["Won"], {"stage": "Won", "count": 2, "countWithValue": 2, "totalValue": 300.1, "weightedValue": 50.05})
        self.assertEqual(stages["Research"], {"stage": "Research", "count": 1, "countWithValue": 0, "totalValue": None, "weightedValue": None})
        self.assertEqual((data["totalCompanies"], data["noStage"]["count"], data["currency"]), (4, 1, configurations.pipeline_currency))


class CurrencyTests(PipelineTestCase):
    def test_the_currency_comes_from_the_environment(self) -> None:
        read = {"SECRET_KEY": "x" * 40}
        self.assertEqual(Configurations.from_reader(read.get).pipeline_currency, "USD")
        self.assertEqual(Configurations.from_reader({**read, "PIPELINE_CURRENCY": "inr"}.get).pipeline_currency, "INR")
        for bad in ("RUPEE", "12$"):
            with self.assertRaises(Exception):
                Configurations.from_reader({**read, "PIPELINE_CURRENCY": bad}.get)
        with mock.patch.object(pipeline_service, "configurations", replace(configurations, pipeline_currency="EUR")):
            self.assertEqual((self.summary()["currency"], self.rows()[0]["currency"]), ("EUR", "EUR"))
