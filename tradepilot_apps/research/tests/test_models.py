from datetime import datetime, timedelta, timezone

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction

from tradepilot_apps.common.exceptions import BusinessRuleError
from tradepilot_apps.evidence.tests.base import EvidenceTestCase
from tradepilot_apps.research.models import ResearchQuestion, ResearchRun

START = datetime(2026, 6, 1, 9, tzinfo=timezone.utc)


class ResearchRunTests(EvidenceTestCase):
    def make(self, **fields) -> ResearchRun:
        return ResearchRun.objects.create(**{
            "company": self.company, "objective": "Who is the buyer?", "max_source_queries": 10, "requested_by": self.sales, **fields})

    def test_defaults(self) -> None:
        run = self.make()
        self.assertEqual((run.status, run.queries_used), ("PLANNED", 0))
        for column in ("stop_reason", "started_at", "finished_at", "identity_confidence_at_start", "identity_confidence_at_end"):
            self.assertIsNone(getattr(run, column), column)
        self.assertIsNotNone(run.updated_at)

    def test_the_query_budget_is_required_there_is_no_default(self) -> None:
        with self.assertRaises(IntegrityError), transaction.atomic():
            ResearchRun.objects.create(company=self.company, objective="x", requested_by=self.sales)

    def test_the_budget_must_be_at_least_one(self) -> None:
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.make(max_source_queries=0)

    def test_queries_used_can_never_exceed_the_budget(self) -> None:
        run = self.make(max_source_queries=3)
        ResearchRun.objects.filter(pk=run.pk).update(queries_used=3)
        with self.assertRaises(IntegrityError), transaction.atomic():
            ResearchRun.objects.filter(pk=run.pk).update(queries_used=4)
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.make(max_source_queries=2, queries_used=3)

    def test_a_finished_run_needs_a_finish_time(self) -> None:
        for status in ("STOPPED_THRESHOLDS_MET", "STOPPED_BUDGET", "STOPPED_NO_PROGRESS", "FAILED", "CANCELLED"):
            with self.subTest(status=status), self.assertRaises(IntegrityError), transaction.atomic():
                self.make(status=status)
            self.make(status=status, finished_at=START)
        self.make(status="RUNNING", started_at=START)

    def test_a_run_cannot_finish_before_it_started(self) -> None:
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.make(started_at=START, finished_at=START - timedelta(hours=1), status="CANCELLED")
        self.make(started_at=START, finished_at=START, status="CANCELLED")

    def test_identity_confidence_is_at_most_100(self) -> None:
        self.make(identity_confidence_at_start=0, identity_confidence_at_end=100)
        for column in ("identity_confidence_at_start", "identity_confidence_at_end"):
            with self.subTest(column=column), self.assertRaises(IntegrityError), transaction.atomic():
                self.make(**{column: 101})


class ResearchQuestionTests(EvidenceTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        cls.first_run = ResearchRun.objects.create(company=cls.company, objective="o", max_source_queries=5, requested_by=cls.sales)
        # An earlier run that already ended: a company has at most one active run (R2).
        cls.other_run = ResearchRun.objects.create(
            company=cls.company, objective="o2", max_source_queries=5, requested_by=cls.sales, status="CANCELLED", finished_at=datetime.now(timezone.utc)
        )

    def make(self, **fields) -> ResearchQuestion:
        return ResearchQuestion.objects.create(**{"run": self.first_run, "text": "Is it a retailer?", "agent_type": "BUSINESS_MODEL", **fields})

    def test_defaults_and_target_fields(self) -> None:
        question = self.make()
        self.assertEqual((question.status, question.sort_order), ("PENDING", 0))
        question.target_fields.add(self.model_field, self.status_field)
        self.assertEqual(question.target_fields.count(), 2)
        self.assertIsNotNone(question.created_at)

    def test_questions_form_a_tree_within_one_run(self) -> None:
        root = self.make()
        child = self.make(parent=root, text="Which channels?")
        self.assertEqual(list(root.children.all()), [child])

    def test_a_parent_must_belong_to_the_same_run(self) -> None:
        root = self.make()
        with self.assertRaises(BusinessRuleError):
            self.make(run=self.other_run, parent=root)

    def test_clean_reports_the_same_rule_as_a_form_error(self) -> None:
        root = self.make()
        question = ResearchQuestion(run=self.other_run, parent=root, text="x", agent_type="COMPANY")
        with self.assertRaises(ValidationError):
            question.clean()

    def test_a_question_cannot_be_its_own_parent(self) -> None:
        question = self.make()
        with self.assertRaises(IntegrityError), transaction.atomic():
            ResearchQuestion.objects.filter(pk=question.pk).update(parent=question)

    def test_answer_confidence_is_at_most_100(self) -> None:
        self.make(answer_confidence=100)
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.make(answer_confidence=101)
