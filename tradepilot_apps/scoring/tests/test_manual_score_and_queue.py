from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from tradepilot_apps.common.models import ComplianceStatus, ScoreDimension, SourceType
from tradepilot_apps.companies.models import Company
from tradepilot_apps.evidence.models import Source
from tradepilot_apps.evidence.services.evidence_intake import EvidenceIntake
from tradepilot_apps.evidence.tests.factories import make_definition
from tradepilot_apps.notes_actions.models import Action
from tradepilot_apps.scoring.models import OpportunityScore, OpportunityScoreComponent, ScoredByType, ScoringConfig
from tradepilot_apps.scoring.services.queue import ScoringQueue
from tradepilot_apps.scoring.services.scoring_engine import ScoringEngine
from tradepilot_apps.scoring.tests.test_scoring_api import ScoringApiTestCase
from tradepilot_apps.scoring.tests.base import even_weights

MANUAL, QUEUE, SUMMARY = "scoring-score-create-manual", "scoring-queue-get-all", "scoring-queue-summary-get"
DIMENSIONS = list(ScoreDimension.values)


def entries(value: int = 80, count: int = len(DIMENSIONS)) -> list[dict]:
    return [{"dimension": name, "value": value, "rationale": f"Because {name}"} for name in DIMENSIONS[:count]]


class ManualCase(ScoringApiTestCase):
    def config(self, minimum: int = 6, weights: dict | None = None) -> ScoringConfig:
        draft = self.draft(minimum_data_rules={"minimum_known_dimensions": minimum}, **({"weights": weights} if weights else {}))
        return ScoringConfig.activate(draft.pk, self.admin)

    def manual(self, company: Company | None = None, components: list | None = None, **extra):
        payload = {"company_id": (company or self.company).pk, "components": entries() if components is None else components, **extra}
        return self.post(MANUAL, payload)

    def system(self, company: Company | None = None, value: int | None = 30) -> OpportunityScore:
        config = ScoringConfig.get_active()
        components = [{"dimension": "COMPANY_FIT", "value": value, "rationale": "r"} if value is not None
                      else {"dimension": "COMPANY_FIT", "insufficient_data_reason": "none"}]
        return OpportunityScore.record(company_id=(company or self.company).pk, config_id=config.pk, scored_by_type=ScoredByType.SYSTEM,
                                       overall_score=value, explanation="x", components=components)

    def rows(self, **query) -> list[dict]:
        response = self.get(QUEUE, **query)
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()["data"]["data"]

    def row(self, company: Company | None = None) -> dict:
        wanted = (company or self.company).pk
        return next(r for r in self.rows(limit=100) if r["companyId"] == wanted)


class ManualScoreTests(ManualCase):
    def test_a_persons_score_is_stored_with_every_dimension(self) -> None:
        self.config()
        response = self.manual(recommended_product=" Cushions ", recommended_next_action="SEND_SAMPLE", pitch_angle="Lead with linen")
        self.assertEqual(response.status_code, 201, response.content)
        data = response.json()["data"]
        self.assertEqual((data["scoredByType"], data["scoredByName"], data["overallScore"], data["priorityTier"], data["researchRunId"]),
                         ("MANUAL", "Example Sales", 80, "HIGH", None))
        self.assertEqual((data["recommendedProduct"], data["recommendedNextAction"], data["pitchAngle"]), ("Cushions", "SEND_SAMPLE", "Lead with linen"))
        self.assertEqual(len(data["components"]), 11)
        self.assertIn("entered by a person", data["explanation"])
        self.assertNotIn("not commercial fit", data["explanation"])
        self.assertFalse(Action.objects.exists())

    def test_the_overall_uses_the_active_weights_and_leaves_missing_dimensions_out(self) -> None:
        weights = {name: 0 for name in DIMENSIONS}
        weights.update({DIMENSIONS[0]: 75, DIMENSIONS[1]: 25})
        self.config(minimum=2, weights=weights)
        components = [{"dimension": DIMENSIONS[0], "value": 100, "rationale": "a"}, {"dimension": DIMENSIONS[1], "value": 0, "rationale": "b"}]
        data = self.manual(components=components).json()["data"]
        self.assertEqual((data["overallScore"], data["priorityTier"], data["recommendedProduct"], data["recommendedNextAction"]), (75, "HIGH", None, None))
        missing = next(c for c in data["components"] if c["dimension"] == DIMENSIONS[2])
        self.assertEqual((missing["value"], missing["insufficientDataReason"]), (None, "Not scored by the person who entered this score"))

    def test_too_few_dimensions_is_refused_and_nothing_is_stored(self) -> None:
        self.config(minimum=6)
        response = self.manual(components=entries(count=5))
        self.assertEqual(response.status_code, 400, response.content)
        self.assertIn("at least 6", str(response.json()["error"]))
        self.assertFalse(OpportunityScore.objects.exists())
        self.assertEqual(self.manual(components=entries(count=6)).status_code, 201)

    def test_bad_input_is_a_400(self) -> None:
        self.config(minimum=1)
        good = entries(count=1)[0]
        bad = (
            [], [{**good, "value": 101}], [{**good, "value": -1}], [{**good, "value": None}], [{**good, "rationale": "  "}],
            [{**good, "rationale": 5}], [{"dimension": good["dimension"], "value": 5}], [{**good, "dimension": "LUCK"}],
            [good, good], "all of them", [{**good, "rationale": "x" * 2001}],
        )
        for components in bad:
            with self.subTest(components=str(components)[:80]):
                self.assertEqual(self.manual(components=components).status_code, 400)
        for extra in ({"recommended_next_action": "SEND_QUOTATION"}, {"recommended_product": "x" * 256}, {"pitch_angle": 5}):
            with self.subTest(extra=str(extra)[:60]):
                self.assertEqual(self.manual(components=[good], **extra).status_code, 400)
        self.assertEqual(self.post(MANUAL, {"company_id": self.company.pk}).status_code, 400)
        self.assertFalse(OpportunityScore.objects.exists())

    def test_blank_optional_fields_are_stored_as_unknown(self) -> None:
        self.config()
        data = self.manual(recommended_product="", recommended_next_action="", pitch_angle=None).json()["data"]
        self.assertEqual((data["recommendedProduct"], data["recommendedNextAction"], data["pitchAngle"]), (None, None, None))

    def test_who_may_score_by_hand_and_when(self) -> None:
        self.assertEqual(self.manual().status_code, 409)  # nothing is ACTIVE
        self.config()
        self.assertEqual(self.post(MANUAL, {"company_id": 999999, "components": entries()}).status_code, 404)
        self.sign_in_as("other.sales@example.com")
        self.assertEqual(self.manual().status_code, 403)
        self.sign_in_as("manager@example.com")
        self.assertEqual(self.manual().status_code, 201)
        self.sign_out()
        self.assertEqual(self.client.post(reverse(MANUAL), {}, format="json").status_code, 401)

    def test_the_text_is_not_logged(self) -> None:
        self.config()
        with self.assertLogs("tradepilot_apps.scoring.views.score", level="INFO") as logs:
            self.manual(pitch_angle="very private pitch", components=[{**e, "rationale": "very private reason"} for e in entries()])
        self.assertNotIn("very private", " ".join(logs.output))


class CurrentScoreTests(ManualCase):
    def setUp(self) -> None:
        super().setUp()
        self.config()

    def test_a_later_system_score_does_not_replace_a_manual_one(self) -> None:
        self.system(value=10)
        manual = self.manual().json()["data"]
        later = self.system(value=30)
        row = self.row()
        self.assertEqual((row["currentScore"], row["currentScoreType"], row["currentScoreId"], row["scoredByName"], row["state"]),
                         (80, "MANUAL", manual["scoreId"], "Example Sales", "SCORED"))
        self.assertEqual((row["systemScore"], row["systemScoreId"]), (30, later.pk))

    def test_a_newer_manual_score_replaces_the_older_one(self) -> None:
        self.manual()
        self.manual(components=entries(40), pitch_angle="Second")
        row = self.row()
        self.assertEqual((row["currentScore"], row["pitchAngle"], row["systemScore"]), (40, "Second", None))
        self.assertEqual(OpportunityScore.objects.count(), 2)

    def test_without_a_manual_score_the_latest_system_one_is_current(self) -> None:
        self.system(value=10)
        self.system(value=20)
        row = self.row()
        self.assertEqual((row["currentScore"], row["currentScoreType"], row["systemScore"], row["recommendedProduct"]), (20, "SYSTEM", 20, None))

    def test_the_pipeline_and_the_brief_show_the_current_score(self) -> None:
        self.manual()
        self.system(value=30)
        row = next(r for r in self.get("companies-pipeline-get-all").json()["data"]["data"] if r["companyId"] == self.company.pk)
        self.assertEqual((row["latestScore"], row["latestScoreType"], row["systemScore"], row["priorityTier"]), (80, "MANUAL", 30, "HIGH"))
        score = self.get("research-brief-get", company_id=self.company.pk).json()["data"]["score"]
        self.assertEqual((score["overallScore"], score["scoredByType"], score["systemScore"]), (80, "MANUAL", 30))

    def test_the_history_keeps_both_kinds(self) -> None:
        self.system(value=30)
        self.manual()
        data = self.get("scoring-score-get-all", company_id=self.company.pk).json()["data"]
        self.assertEqual([r["scoredByType"] for r in data["data"]], ["MANUAL", "SYSTEM"])
        self.assertEqual([r["scoredByName"] for r in data["data"]], ["Example Sales", None])
        self.assertEqual(self.get("scoring-score-get-all", sort_by="scoredByName").status_code, 400)

    def test_the_engine_still_explains_what_a_system_score_measures(self) -> None:
        self.assertIn("not commercial fit", ScoringEngine.score_company(self.company.pk).explanation)


class QueueTests(ManualCase):
    def setUp(self) -> None:
        super().setUp()
        self.config()
        Company.remove(self.company.pk)
        self.alpha = Company.create("alpha", self.user.pk, country_code="DE", owner_id=self.manager.pk)
        self.bravo = Company.create("Bravo", self.user.pk, country_code="DE", primary_domain="bravo.example")
        self.charlie = Company.create("Charlie", self.user.pk, country_code="US")
        self.category = make_definition("product.primary_product_category")

    def categorise(self, company: Company, value: str, source: Source | None = None) -> None:
        source = source or Source.objects.create(source_type=SourceType.NEWS_PRESS, url=f"https://s{company.pk}.example", title="t")
        EvidenceIntake.add_claim(company=company, definition=self.category, value=value, source_type=SourceType.NEWS_PRESS,
                                 source=source, supporting_evidence="q")

    def names(self, **query) -> list[str]:
        return [r["displayName"] for r in self.rows(**query)]

    def score_two(self) -> None:
        self.manual(self.alpha, entries(90))
        self.system(self.bravo, 35)

    def test_every_company_is_there_scored_or_pending(self) -> None:
        self.score_two()
        self.system(self.charlie, None)  # a score with too little data leaves the company pending
        self.assertEqual(self.names(), ["alpha", "Bravo", "Charlie"])
        row = self.row(self.charlie)
        self.assertEqual((row["state"], row["currentScore"], row["currentScoreType"]), ("PENDING", None, "SYSTEM"))
        self.assertIsNotNone(row["scoredAt"])
        self.assertEqual(self.names(state="PENDING"), ["Charlie"])
        self.assertEqual(self.names(state="SCORED"), ["alpha", "Bravo"])

    def test_a_company_never_scored_is_all_unknown(self) -> None:
        row = self.row(self.charlie)
        for key in ("currentScoreId", "currentScore", "currentScoreType", "scoredAt", "systemScore", "productCategory", "ownerName"):
            self.assertIsNone(row[key], key)
        self.assertEqual(row["state"], "PENDING")

    def test_filters_combine(self) -> None:
        self.categorise(self.alpha, "Home Furniture")
        self.categorise(self.charlie, "Furniture")
        self.assertEqual(self.names(category="FURNIT"), ["alpha", "Charlie"])
        self.assertEqual(self.names(category="furniture", country_code="de"), ["alpha"])
        self.assertEqual(self.names(owner_id=self.manager.pk), ["alpha"])
        self.assertEqual(self.names(search_key="bravo.exa"), ["Bravo"])
        self.assertEqual(self.names(state="", category="", country_code="", owner_id=""), ["alpha", "Bravo", "Charlie"])
        self.assertEqual(self.row(self.alpha)["productCategoryStatus"], "UNVERIFIED")

    def test_a_category_from_a_restricted_source_is_unknown(self) -> None:
        hidden = Source.objects.create(source_type=SourceType.NEWS_PRESS, url="https://r.example", title="t", compliance_status=ComplianceStatus.RESTRICTED)
        self.categorise(self.alpha, "Secret goods", hidden)
        self.assertIsNone(self.row(self.alpha)["productCategory"])
        self.assertEqual(self.names(category="secret"), [])

    def test_sorting_puts_unscored_companies_last_both_ways(self) -> None:
        self.score_two()
        self.assertEqual(self.names(sort_by="currentScore"), ["Bravo", "alpha", "Charlie"])
        self.assertEqual(self.names(sort_by="currentScore", sort_order="desc"), ["alpha", "Bravo", "Charlie"])
        self.assertEqual(self.names(sort_by="scoredAt", sort_order="desc"), ["Bravo", "alpha", "Charlie"])
        self.assertEqual(self.names(sort_by="displayName", sort_order="desc"), ["Charlie", "Bravo", "alpha"])

    def test_paging_values_and_deleted_companies(self) -> None:
        data = self.get(QUEUE, limit=2, page_num=2, values="displayName,state").json()["data"]
        self.assertEqual((data["data"], data["totalCount"]), ([{"displayName": "Charlie", "state": "PENDING"}], 3))
        Company.remove(self.charlie.pk)
        self.assertEqual(self.names(), ["alpha", "Bravo"])

    def test_the_totals(self) -> None:
        empty = self.get(SUMMARY).json()["data"]
        self.assertEqual(empty, {"records": 3, "scored": 0, "pending": 3, "averageScore": None})
        self.score_two()
        self.assertEqual(self.get(SUMMARY).json()["data"], {"records": 3, "scored": 2, "pending": 1, "averageScore": 62.5})
        self.assertEqual(self.get(SUMMARY, country_code="us").json()["data"], {"records": 1, "scored": 0, "pending": 1, "averageScore": None})

    def test_bad_parameters(self) -> None:
        for query in ({"state": "DONE"}, {"sort_by": "countryCode"}, {"sort_by": "password"}, {"filter_key": "state", "filter_value": "SCORED"},
                      {"owner_id": "x"}, {"country_code": "DEU"}, {"values": "secret"}):
            with self.subTest(query=query):
                self.assertEqual(self.get(QUEUE, **query).status_code, 400)

    def test_the_number_of_queries_does_not_grow(self) -> None:
        self.score_two()
        self.categorise(self.alpha, "Furniture")
        with CaptureQueriesContext(connection) as before:
            ScoringQueue.rows()
        for number in range(5):
            company = Company.create(f"More {number}", self.user.pk)
            self.manual_for(company)
        with CaptureQueriesContext(connection) as after:
            ScoringQueue.rows()
        self.assertEqual(len(after), len(before))

    def manual_for(self, company: Company) -> None:
        ScoringEngine.score_manually(company.pk, self.user, {name: (50, "r") for name in DIMENSIONS})

    def test_any_signed_in_person_may_read(self) -> None:
        self.sign_in_as("other.sales@example.com")
        self.assertEqual((self.get(QUEUE).status_code, self.get(SUMMARY).status_code), (200, 200))
        self.sign_out()
        self.assertEqual((self.get(QUEUE).status_code, self.get(SUMMARY).status_code), (401, 401))
