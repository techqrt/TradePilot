from datetime import datetime, timezone

from django.db import IntegrityError, transaction

from tradepilot_apps.common.exceptions import BusinessRuleError, NotFoundError
from tradepilot_apps.companies.models import Company
from tradepilot_apps.evidence.tests.factories import make_claim
from tradepilot_apps.research.models import ResearchRun
from tradepilot_apps.scoring.models import OpportunityScore, OpportunityScoreComponent
from tradepilot_apps.scoring.tests.base import ScoringTestCase

AT = datetime(2026, 6, 1, 9, tzinfo=timezone.utc)


def component(dimension: str = "COMPANY_FIT", **fields) -> dict:
    return {"dimension": dimension, "value": 70, "rationale": "Mid-size importer", **fields}


class OpportunityScoreRecordTests(ScoringTestCase):
    def setUp(self) -> None:
        self.config = self.make_active_config()

    def record(self, **fields) -> OpportunityScore:
        values = {"company_id": self.company.pk, "config_id": self.config.pk, "scored_by_type": "SYSTEM",
                  "overall_score": 70, "explanation": "Strong company fit", "components": [component()]}
        return OpportunityScore.record(**{**values, **fields})

    def test_a_score_is_stored_with_its_components_and_evidence(self) -> None:
        claim = make_claim(self.company, self.status_field, "x")
        score = self.record(priority_tier="HIGH", components=[
            component(evidence_claim_ids=[claim.pk], weight_used=10),
            component("PRODUCT_FIT", value=None, rationale="", insufficient_data_reason="No product data yet"),
        ])
        self.assertEqual((score.overall_score, score.priority_tier, score.scored_by_type, score.config), (70, "HIGH", "SYSTEM", self.config))
        self.assertEqual(score.components.count(), 2)
        fit = score.components.get(dimension="COMPANY_FIT")
        self.assertEqual(list(fit.evidence_claims.all()), [claim])
        self.assertIsNone(score.components.get(dimension="PRODUCT_FIT").value)

    def test_insufficient_data_is_a_valid_result(self) -> None:
        score = self.record(overall_score=None, explanation="", components=[
            component(value=None, rationale="", insufficient_data_reason="Nothing known")])
        self.assertIsNone(score.overall_score)
        self.assertIsNone(score.priority_tier)

    def test_there_is_no_score_without_an_active_config(self) -> None:
        draft = self.make_config(2)
        with self.assertRaises(BusinessRuleError):
            self.record(config_id=draft.pk)
        self.config.status = "RETIRED"
        self.config.save()
        with self.assertRaises(BusinessRuleError):
            self.record()
        with self.assertRaises(NotFoundError):
            self.record(config_id=99999)
        self.assertEqual(OpportunityScore.objects.count(), 0)

    def test_the_company_must_exist_and_be_active(self) -> None:
        with self.assertRaises(NotFoundError):
            self.record(company_id=99999)
        Company.remove(self.company.pk)
        with self.assertRaises(NotFoundError):
            self.record()

    def test_an_overall_score_needs_an_explanation_and_components(self) -> None:
        for fields in ({"explanation": ""}, {"explanation": "  "}, {"components": []}):
            with self.subTest(fields=fields), self.assertRaises(BusinessRuleError):
                self.record(**fields)
        self.assertEqual(OpportunityScore.objects.count(), 0)

    def test_a_manual_score_needs_an_active_person_and_a_system_score_forgets_the_person(self) -> None:
        for person in (None,):
            with self.assertRaises(BusinessRuleError):
                self.record(scored_by_type="MANUAL", scored_by=person)
        self.sales.is_active = False
        with self.assertRaises(BusinessRuleError):
            self.record(scored_by_type="MANUAL", scored_by=self.sales)
        self.assertEqual(self.record(scored_by_type="MANUAL", scored_by=self.manager).scored_by, self.manager)
        self.assertIsNone(self.record(scored_by_type="SYSTEM", scored_by=self.manager).scored_by)
        with self.assertRaises(BusinessRuleError):
            self.record(scored_by_type="ROBOT")

    def test_dimensions_must_be_known_and_unique(self) -> None:
        for components in ([component("VIBES")], [component(), component()]):
            with self.subTest(components=components), self.assertRaises(BusinessRuleError):
                self.record(components=components)

    def test_claims_must_exist_and_belong_to_the_company(self) -> None:
        other = Company.create("Other Co", self.admin.pk)
        foreign = make_claim(other, self.status_field, "x")
        for ids in ([foreign.pk], [99999]):
            with self.subTest(ids=ids), self.assertRaises(BusinessRuleError):
                self.record(components=[component(evidence_claim_ids=ids)])
        self.assertEqual(OpportunityScore.objects.count(), 0)

    def test_the_run_must_belong_to_the_same_company(self) -> None:
        other = Company.create("Other Co", self.admin.pk)
        foreign = ResearchRun.objects.create(company=other, objective="o", max_source_queries=3, requested_by=self.sales)
        mine = ResearchRun.objects.create(company=self.company, objective="o", max_source_queries=3, requested_by=self.sales)
        with self.assertRaises(BusinessRuleError):
            self.record(research_run_id=foreign.pk)
        self.assertEqual(self.record(research_run_id=mine.pk).research_run, mine)

    def test_a_failure_halfway_stores_nothing(self) -> None:
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.record(components=[component(), component("PRODUCT_FIT", value=70, rationale="")])
        self.assertEqual((OpportunityScore.objects.count(), OpportunityScoreComponent.objects.count()), (0, 0))

    def test_each_computation_is_a_new_row(self) -> None:
        first, second = self.record(), self.record(overall_score=80)
        self.assertNotEqual(first.pk, second.pk)
        self.assertEqual(OpportunityScore.objects.filter(company=self.company).count(), 2)


class OpportunityScoreRuleTests(ScoringTestCase):
    def setUp(self) -> None:
        self.config = self.make_active_config()

    def make(self, **fields) -> OpportunityScore:
        return OpportunityScore.objects.create(**{
            "company": self.company, "config": self.config, "scored_by_type": "SYSTEM", "overall_score": 50,
            "explanation": "why", **fields})

    def test_range_explanation_tier_and_scorer_rules(self) -> None:
        self.make(overall_score=0)
        self.make(overall_score=100)
        for fields in ({"overall_score": 101}, {"explanation": ""}, {"overall_score": None, "explanation": "", "priority_tier": "HIGH"},
                       {"scored_by_type": "MANUAL"}):
            with self.subTest(fields=fields), self.assertRaises(IntegrityError), transaction.atomic():
                self.make(**fields)
        self.make(overall_score=None, explanation="", priority_tier=None)

    def test_a_score_is_never_edited_or_deleted(self) -> None:
        score = self.make()
        score.overall_score = 99
        with self.assertRaises(BusinessRuleError):
            score.save()
        with self.assertRaises(BusinessRuleError):
            score.delete()
        score.refresh_from_db()
        self.assertEqual(score.overall_score, 50)

    def test_components_follow_the_rules_and_are_never_edited(self) -> None:
        score = self.make()
        make = lambda **f: OpportunityScoreComponent.objects.create(**{"score": score, "dimension": "COMPANY_FIT", "value": 5, "rationale": "r", **f})
        row = make()
        for fields in ({"value": 101}, {"weight_used": 101}, {"value": None, "insufficient_data_reason": ""}, {"rationale": ""},
                       {"dimension": "COMPANY_FIT"}):
            with self.subTest(fields=fields), self.assertRaises(IntegrityError), transaction.atomic():
                make(**{"dimension": "PRODUCT_FIT", **fields})
        make(dimension="MARKET_FIT", weight_used=0)
        make(dimension="SOURCING_FIT", value=None, rationale="", insufficient_data_reason="none")
        row.value = 6
        with self.assertRaises(BusinessRuleError):
            row.save()
