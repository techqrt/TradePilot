from io import StringIO
from unittest import mock

from django.core.management import CommandError, call_command
from django.db import connection
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from tradepilot_apps.accounts.models import User
from tradepilot_apps.companies.models import Company
from tradepilot_apps.companies.services.pipeline import Pipeline
from tradepilot_apps.companies.services.sample_data import ADMIN, MANAGER, SALES
from tradepilot_apps.dictionary.models import FieldDefinition
from tradepilot_apps.evidence.models import ConflictSet, EvidenceClaim, ProfileField, Source
from tradepilot_apps.notes_actions.models import Action, ActionSuggestion, Note
from tradepilot_apps.research.models import ProviderCallLog, ProviderConfig, ResearchRun
from tradepilot_apps.scoring.models import OpportunityScore, ScoringConfig
from tradepilot_apps.scoring.services.queue import ScoringQueue
from tradepilot_apps.tanshu.models import TanshuCapability

SAMPLE = {"NAME": "/somewhere/sample.sqlite3"}


def run() -> str:
    out = StringIO()
    call_command("seed_demo_data", stdout=out)
    return out.getvalue()


@override_settings(DEBUG=True)
class RefusalTests(TestCase):
    def refused(self, words: str, name: str = SAMPLE["NAME"]) -> None:
        with mock.patch.dict(connection.settings_dict, {"NAME": name}):
            with self.assertRaisesMessage(CommandError, words):
                run()
        self.assertFalse(Company.objects.exists())

    def test_only_with_debug_on(self) -> None:
        with override_settings(DEBUG=False):
            self.refused("DEBUG must be on")

    def test_only_into_the_sample_file(self) -> None:
        for name in ("/somewhere/db.sqlite3", "/somewhere/sample.sqlite3.bak", "/sample.sqlite3/db.sqlite3"):
            with self.subTest(name=name):
                self.refused("only goes into sample.sqlite3", name)

    def test_only_on_sqlite(self) -> None:
        with mock.patch.object(connection, "vendor", "postgresql"):
            self.refused("only goes into sample.sqlite3")

    def test_never_next_to_other_records(self) -> None:
        User.objects.create_user("real@example.com", "A-long-passw0rd-here", name="Real")
        self.refused("already holds other records")
        self.assertEqual(User.objects.count(), 1)


class SeededTests(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        with override_settings(DEBUG=True), mock.patch.dict(connection.settings_dict, SAMPLE):
            cls.output = run()

    def test_the_three_logins_are_shown_once_and_work(self) -> None:
        lines = dict(line.split() for line in self.output.splitlines() if line.startswith("  "))
        self.assertEqual(set(lines), {ADMIN, MANAGER, SALES})
        self.assertEqual(len(set(lines.values())), 3)
        for email, password in lines.items():
            response = APIClient().post("/api/v1/auth/login/", {"email": email, "password": password}, format="json")
            self.assertEqual(response.status_code, 200, email)
        self.assertEqual([User.objects.get(email=e).role for e in (ADMIN, MANAGER, SALES)], ["ADMIN", "MANAGER", "SALES"])

    def test_running_again_changes_nothing(self) -> None:
        before = [model.objects.count() for model in (User, Company, OpportunityScore, EvidenceClaim, Action)]
        with override_settings(DEBUG=True), mock.patch.dict(connection.settings_dict, SAMPLE):
            self.assertIn("nothing changed", run())
        self.assertEqual([model.objects.count() for model in (User, Company, OpportunityScore, EvidenceClaim, Action)], before)

    def test_everything_made_up_uses_example_addresses(self) -> None:
        self.assertEqual(Company.objects.count(), 12)
        self.assertTrue(all(c.primary_domain.endswith(".example") for c in Company.objects.all()))
        self.assertTrue(all(".example/" in s.url for s in Source.objects.all()))

    def test_no_research_and_no_approval(self) -> None:
        self.assertEqual((ResearchRun.objects.count(), ProviderCallLog.objects.count(), ProviderConfig.objects.count()), (0, 0, 0))
        self.assertFalse(FieldDefinition.objects.filter(dictionary_status="APPROVED").exists())
        self.assertIn("SAMPLE ONLY", ScoringConfig.get_active().formula_description)

    def test_the_queue_has_every_kind_of_score(self) -> None:
        rows = {r["display_name"]: r for r in ScoringQueue.rows()}
        self.assertEqual((rows["Westfield Home"]["current_score"], rows["Westfield Home"]["priority_tier"]), (94, "HIGH"))
        self.assertEqual((rows["Alpine Living"]["priority_tier"], rows["Urban Habitat"]["priority_tier"]), ("MEDIUM", "LOW"))
        self.assertEqual((rows["Northstar Retail"]["state"], rows["Northstar Retail"]["current_score_type"]), ("PENDING", "SYSTEM"))
        self.assertIsNone(rows["Parklife Design"]["current_score_id"])
        self.assertEqual(ScoringQueue.summary()["scored"], 10)

    def test_the_pipeline_is_filled(self) -> None:
        data = Pipeline.summary()
        counts = {s["stage"]: s["count"] for s in data["stages"]}
        self.assertEqual((counts["Research"], counts["Contacted"], counts["Qualified"], counts["Quotation"], counts["Won"]), (2, 1, 1, 1, 1))
        self.assertEqual((data["noStage"]["count"], data["unrecognised"]["count"]), (6, 0))

    def test_the_cases_the_screens_need_exist(self) -> None:
        statuses = set(ProfileField.objects.values_list("verification_status", flat=True))
        self.assertEqual(statuses, {"VERIFIED", "USER_PROVIDED", "INFERRED", "UNVERIFIED", "CONFLICTING"})
        self.assertEqual(ConflictSet.objects.filter(status="OPEN").count(), 1)
        self.assertTrue(Source.objects.filter(compliance_status="RESTRICTED").exists())
        self.assertEqual(set(ActionSuggestion.objects.values_list("suggestion_type", flat=True)),
                         {"NEXT_ACTION", "OPENING_MESSAGE", "APPROACH", "TIMING", "CONTACT_TO_APPROACH", "RESEARCH_GAP"})
        self.assertEqual(set(Action.objects.values_list("status", flat=True)), {"DRAFT", "OPEN", "DONE"})
        self.assertEqual((Note.objects.count(), TanshuCapability.objects.count()), (2, 2))
        self.assertTrue(all(c.product_name.startswith("Sample") for c in TanshuCapability.objects.all()))
