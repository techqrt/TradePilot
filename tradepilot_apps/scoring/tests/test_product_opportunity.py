from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone

from tradepilot_apps.common.exceptions import BusinessRuleError
from tradepilot_apps.companies.models import Company
from tradepilot_apps.research.models import ResearchRun
from tradepilot_apps.scoring.models import ProductOpportunity
from tradepilot_apps.scoring.tests.base import ScoringTestCase
from tradepilot_apps.tanshu.models import TanshuCapability


class ProductOpportunityTests(ScoringTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        cls.run_ = ResearchRun.objects.create(company=cls.company, objective="o", max_source_queries=3, requested_by=cls.sales)
        # An earlier run that already ended: a company has at most one active run (R2).
        cls.other_run = ResearchRun.objects.create(
            company=cls.company, objective="o2", max_source_queries=3, requested_by=cls.sales, status="CANCELLED", finished_at=timezone.now()
        )

    def make(self, **fields) -> ProductOpportunity:
        return ProductOpportunity.objects.create(**{
            "company": self.company, "opportunity_kind": "TOP_OPPORTUNITY", "rank": 1, "title": "Cotton throws",
            "rationale": "Sells home textiles", "generated_by": "test-generator", **fields})

    def test_a_recommendation_starts_as_inferred(self) -> None:
        row = self.make()
        self.assertEqual(row.verification_status, "INFERRED")
        self.assertIsNone(row.capability)
        self.assertIsNone(row.gap_description)

    def test_it_cannot_be_verified_without_a_verified_claim(self) -> None:
        with self.assertRaises(BusinessRuleError):
            self.make(verification_status="VERIFIED")

    def test_a_capability_can_be_linked(self) -> None:
        capability = TanshuCapability.objects.create(category="Textiles", product_name="Throw", created_by=self.admin)
        self.assertEqual(self.make(capability=capability).capability, capability)

    def test_rank_is_one_to_three_and_only_for_top_opportunities(self) -> None:
        self.make(rank=3)
        self.make(opportunity_kind="WHITE_SPACE", rank=None, gap_description="No outdoor range")
        for fields in ({"rank": 4}, {"rank": 0}, {"rank": None}, {"opportunity_kind": "WHITE_SPACE", "rank": 2}):
            with self.subTest(fields=fields), self.assertRaises(IntegrityError), transaction.atomic():
                self.make(**fields)

    def test_one_top_opportunity_per_rank_within_a_run(self) -> None:
        self.make(research_run=self.run_, rank=1)
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.make(research_run=self.run_, rank=1, title="again")
        self.make(research_run=self.run_, rank=2)
        self.make(research_run=self.other_run, rank=1)
        self.make(research_run=self.run_, opportunity_kind="WHITE_SPACE", rank=None)
        self.make(research_run=self.run_, opportunity_kind="WHITE_SPACE", rank=None, title="another gap")

    def test_runless_top_opportunities_are_unique_per_company_and_rank_too(self) -> None:
        self.make(rank=1)
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.make(rank=1, title="again")
        self.make(rank=2)
        self.make(rank=1, company=Company.create("Other Co", self.admin.pk))
        self.make(rank=1, research_run=self.run_)

    def test_the_kind_is_restricted_to_the_enum(self) -> None:
        with self.assertRaises(ValidationError):
            ProductOpportunity(company=self.company, opportunity_kind="SURE_THING", title="t", rationale="r", generated_by="g").full_clean()
