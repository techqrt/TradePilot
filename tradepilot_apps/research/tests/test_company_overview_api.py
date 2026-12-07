from django.urls import reverse

from tradepilot_apps.common.models import SourceType, VerificationStatus
from tradepilot_apps.companies.models import Company, Contact
from tradepilot_apps.evidence.tests.api_base import EvidenceApiTestCase
from tradepilot_apps.evidence.tests.factories import make_definition, make_source
from tradepilot_apps.notes_actions.models import ActionSuggestion
from tradepilot_apps.research.models import ResearchGap
from tradepilot_apps.scoring.models import ProductOpportunity, ScoringConfig
from tradepilot_apps.scoring.services.scoring_engine import ScoringEngine
from tradepilot_apps.scoring.tests.base import even_weights

BRIEF, COVERAGE = "research-brief-get", "research-coverage-get"


class OverviewAccessTests(EvidenceApiTestCase):
    def test_both_need_a_signed_in_user_and_a_real_company(self) -> None:
        for name in (BRIEF, COVERAGE):
            with self.subTest(name=name):
                self.assertEqual(self.get(name, company_id=self.company.pk).status_code, 200)
                self.assertEqual(self.get(name).status_code, 400)
                self.assertEqual(self.get(name, company_id=999999).status_code, 404)
                self.sign_out()
                self.assertEqual(self.get(name, company_id=self.company.pk).status_code, 401)
                self.sign_in()

    def test_they_cannot_be_written_over_http(self) -> None:
        for name in (BRIEF, COVERAGE):
            for method in ("post", "put", "patch", "delete"):
                with self.subTest(name=name, method=method):
                    self.assertEqual(getattr(self.client, method)(reverse(name), {}, format="json").status_code, 405)

    def test_a_deactivated_company_is_not_found(self) -> None:
        Company.remove(self.company.pk)
        for name in (BRIEF, COVERAGE):
            self.assertEqual(self.get(name, company_id=self.company.pk).status_code, 404)


class CoverageTests(EvidenceApiTestCase):
    def coverage(self) -> dict:
        response = self.get(COVERAGE, company_id=self.company.pk)
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()["data"]

    def layer(self, data: dict, name: str) -> dict:
        return next(layer for layer in data["layers"] if layer["layer"] == name)

    def test_a_company_with_no_evidence_has_no_layer_found(self) -> None:
        data = self.coverage()
        self.assertEqual((data["layersFound"], data["layersTotal"], data["fieldsWithEvidence"]), (0, 12, 0))
        self.assertTrue(all(layer["status"] == "NOT_FOUND" and layer["claimCount"] == 0 for layer in data["layers"]))
        self.assertEqual((data["fieldsBelowMinimumCategories"], data["openGapsByReason"]), ([], []))

    def test_a_layer_counts_its_claims_and_fields(self) -> None:
        self.research(self.status_field, "Active", source_type=SourceType.OFFICIAL_COMPANY)
        self.research(self.model_field, "Retailer", source_type=SourceType.BUSINESS_DOCUMENT)
        self.research(self.model_field, "Retailer", source_type=SourceType.NEWS_PRESS)
        data = self.coverage()
        website, news = self.layer(data, "Company Website"), self.layer(data, "News & Hiring Signals")
        self.assertEqual((website["status"], website["claimCount"], website["fieldCount"]), ("FOUND", 2, 2))
        self.assertEqual((news["status"], news["claimCount"], news["fieldCount"]), ("FOUND", 1, 1))
        self.assertEqual(data["layersFound"], 2)
        self.assertIsNotNone(news["latestEvidenceAt"])
        self.assertEqual(self.layer(data, "Company Website")["sourceTypes"], ["OFFICIAL_COMPANY", "BUSINESS_DOCUMENT"])

    def test_a_restricted_source_is_not_counted(self) -> None:
        self.research(self.status_field, "Active", source=self.restricted_source(SourceType.RETAILER_WEBSITE), source_type=SourceType.RETAILER_WEBSITE)
        data = self.coverage()
        self.assertEqual(self.layer(data, "Retailer / Ecommerce")["status"], "NOT_FOUND")
        self.assertEqual(data["fieldsWithEvidence"], 0)

    def test_other_companies_evidence_is_not_counted(self) -> None:
        other = Company.create("Other Co", self.admin.pk)
        self.research(self.status_field, "Active", company=other)
        self.assertEqual(self.coverage()["layersFound"], 0)

    def test_a_field_with_fewer_source_categories_than_the_dictionary_asks_is_listed(self) -> None:
        self.research(self.model_field, "Retailer", source_type=SourceType.OFFICIAL_COMPANY)
        self.research(self.status_field, "Active", source_type=SourceType.OFFICIAL_COMPANY)
        data = self.coverage()
        self.assertEqual(data["fieldsWithEvidence"], 2)
        self.assertEqual(data["fieldsBelowMinimumCategories"],
                         [{"fieldKey": "company.business_model", "label": "Business model", "categoriesFound": 1, "categoriesNeeded": 3}])

    def test_a_field_with_enough_categories_is_not_listed(self) -> None:
        self.verified_by_three_sources(self.model_field, "Retailer")
        data = self.coverage()
        self.assertEqual(data["fieldsBelowMinimumCategories"], [])
        self.assertEqual(data["fieldsWithEvidence"], 1)

    def test_a_restricted_claim_does_not_count_as_a_category(self) -> None:
        self.research(self.model_field, "Retailer", source_type=SourceType.OFFICIAL_COMPANY)
        self.research(self.model_field, "Retailer", source=self.restricted_source(SourceType.NEWS_PRESS), source_type=SourceType.NEWS_PRESS)
        self.research(self.model_field, "Retailer", source_type=SourceType.GOVERNMENT_REGISTRY)
        row = self.coverage()["fieldsBelowMinimumCategories"][0]
        self.assertEqual(row["categoriesFound"], 2)

    def test_open_gaps_are_counted_by_reason_and_closed_ones_are_not(self) -> None:
        for definition, reason in ((self.status_field, "UNKNOWN"), (self.model_field, "UNKNOWN"), (self.stage, "AMBIGUOUS")):
            ResearchGap.objects.create(company=self.company, field_definition=definition, description="d", reason=reason)
        ResearchGap.objects.create(company=self.company, description="d", reason="UNAVAILABLE", status="RESOLVED")
        self.assertEqual(self.coverage()["openGapsByReason"], [{"reason": "AMBIGUOUS", "count": 1}, {"reason": "UNKNOWN", "count": 2}])

    def test_the_response_has_exactly_the_documented_keys(self) -> None:
        data = self.coverage()
        self.assertEqual(set(data), {"companyId", "companyName", "layers", "layersFound", "layersTotal", "fieldsWithEvidence",
                                     "fieldsBelowMinimumCategories", "openGapsByReason"})
        self.assertEqual(set(data["layers"][0]), {"layer", "sourceTypes", "status", "claimCount", "fieldCount", "latestEvidenceAt"})


class BriefTests(EvidenceApiTestCase):
    def brief(self) -> dict:
        response = self.get(BRIEF, company_id=self.company.pk)
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()["data"]

    def test_a_company_with_nothing_stored_gets_an_honest_empty_brief(self) -> None:
        data = self.brief()
        self.assertEqual((data["companyName"], data["score"], data["opportunities"], data["suggestions"], data["keyContacts"]),
                         ("Example Co", None, [], [], []))
        self.assertEqual((data["openConflicts"], data["openGaps"]), (0, 0))
        self.assertIn("No model wrote this text", data["note"])
        fact = next(f for f in data["facts"] if f["fieldKey"] == "company.business_model")
        self.assertEqual((fact["value"], fact["verificationStatus"], fact["claimCount"]), (None, None, 0))

    def test_a_fact_shows_its_value_status_and_claim_count(self) -> None:
        self.research(self.model_field, "Retailer")
        fact = next(f for f in self.brief()["facts"] if f["fieldKey"] == "company.business_model")
        self.assertEqual((fact["value"], fact["verificationStatus"], fact["claimCount"]), ("Retailer", "UNVERIFIED", 1))

    def test_a_fact_resting_only_on_a_restricted_source_is_withheld(self) -> None:
        self.research(self.model_field, "Retailer", source=self.restricted_source(SourceType.NEWS_PRESS), source_type=SourceType.NEWS_PRESS)
        fact = next(f for f in self.brief()["facts"] if f["fieldKey"] == "company.business_model")
        self.assertEqual((fact["value"], fact["claimCount"]), (None, 0))

    def test_the_latest_score_is_shown(self) -> None:
        config = ScoringConfig.activate(ScoringConfig.objects.create(version=1, weights=even_weights(), formula_description="Synthetic").pk, self.admin)
        ScoringEngine.score_company(self.company.pk)
        score = self.brief()["score"]
        self.assertEqual((score["configVersion"], score["overallScore"], score["priorityTier"]), (config.version, None, None))

    def test_only_the_newest_runs_recommendations_are_shown_and_labelled(self) -> None:
        from tradepilot_apps.research.models import ResearchRun

        from django.utils import timezone

        old = ResearchRun.objects.create(company=self.company, objective="o", max_source_queries=5, requested_by=self.admin,
                                         status="STOPPED_THRESHOLDS_MET", started_at=timezone.now(), finished_at=timezone.now())
        new = ResearchRun.objects.create(company=self.company, objective="o", max_source_queries=5, requested_by=self.admin)
        for run_row, title in ((old, "Old idea"), (new, "New idea")):
            ProductOpportunity.objects.create(company=self.company, opportunity_kind="TOP_OPPORTUNITY", rank=1, title=title,
                                              rationale="r", generated_by="g", research_run=run_row)
        rows = self.brief()["opportunities"]
        self.assertEqual([r["title"] for r in rows], ["New idea"])
        self.assertEqual((rows[0]["label"], rows[0]["verificationStatus"]), ("Recommendation", "INFERRED"))

    def test_open_suggestions_are_listed_and_decided_ones_are_not(self) -> None:
        for number, state in enumerate(("SUGGESTED", "DISMISSED")):
            ActionSuggestion.objects.create(company=self.company, suggestion_type="NEXT_ACTION", title=f"Suggestion {number}",
                                            rationale="r", generated_by="g", dedupe_key=f"k{number}", state=state,
                                            **({"decided_by": self.admin, "decided_at": self.company.created_at, "decision_reason": "no"} if state == "DISMISSED" else {}))
        rows = self.brief()["suggestions"]
        self.assertEqual([r["title"] for r in rows], ["Suggestion 0"])
        self.assertEqual((rows[0]["label"], rows[0]["verificationStatus"]), ("Recommendation", "INFERRED"))

    def test_contacts_show_name_and_role_only_and_hide_do_not_contact(self) -> None:
        Contact.create(self.company.pk, "Ada Buyer", self.admin.pk, job_title="Head of Buying", email="ada@example.com")
        hidden = Contact.create(self.company.pk, "Bo Blocked", self.admin.pk)
        Contact.objects.filter(pk=hidden.pk).update(do_not_contact=True)
        rows = self.brief()["keyContacts"]
        self.assertEqual([r["fullName"] for r in rows], ["Ada Buyer"])
        self.assertEqual(set(rows[0]), {"contactId", "fullName", "jobTitle", "buyingRole"})

    def test_key_contacts_are_ranked_by_buying_role_then_seniority_then_influence_then_name(self) -> None:
        def add(name: str, **fields) -> None:
            Contact.create(self.company.pk, name, self.admin.pk, **fields)

        add("Zed Unset")
        add("Yan Other", buying_role="OTHER", seniority="C_LEVEL")
        add("Xia Tech", buying_role="TECHNICAL_INFLUENCER", seniority="C_LEVEL")
        add("Wes Manager", buying_role="ECONOMIC_BUYER", seniority="MANAGER")
        add("Vic Low", buying_role="ECONOMIC_BUYER", seniority="VP", influence_level="LOW")
        add("Uma High", buying_role="ECONOMIC_BUYER", seniority="VP", influence_level="HIGH")
        add("Tom Same", buying_role="ECONOMIC_BUYER", seniority="VP", influence_level="HIGH")
        add("Sam Approver", buying_role="FINAL_APPROVER", seniority="C_LEVEL")
        names = [r["fullName"] for r in self.brief()["keyContacts"]]
        self.assertEqual(names, ["Tom Same", "Uma High", "Vic Low", "Wes Manager", "Sam Approver"])   # five at most
        Contact.objects.filter(full_name="Tom Same").update(do_not_contact=True)
        self.assertNotIn("Tom Same", [r["fullName"] for r in self.brief()["keyContacts"]])

    def test_seniority_counts_before_influence_within_one_buying_role(self) -> None:
        Contact.create(self.company.pk, "Ann Junior Influencer", self.admin.pk, buying_role="CATEGORY_BUYER", seniority="MANAGER", influence_level="HIGH")
        Contact.create(self.company.pk, "Bea Senior Quiet", self.admin.pk, buying_role="CATEGORY_BUYER", seniority="VP", influence_level="LOW")
        self.assertEqual([r["fullName"] for r in self.brief()["keyContacts"]], ["Bea Senior Quiet", "Ann Junior Influencer"])

    def test_conflicts_and_gaps_are_counted(self) -> None:
        self.conflict()
        ResearchGap.objects.create(company=self.company, description="d", reason="UNKNOWN")
        data = self.brief()
        self.assertEqual((data["openConflicts"], data["openGaps"]), (1, 1))

    def test_the_response_has_exactly_the_documented_keys(self) -> None:
        self.assertEqual(set(self.brief()), {"companyId", "companyName", "identityConfidence", "facts", "score", "opportunities",
                                             "suggestions", "keyContacts", "openConflicts", "openGaps", "note"})
