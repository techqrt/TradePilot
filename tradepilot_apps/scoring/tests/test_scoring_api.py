from django.urls import reverse

from tradepilot_apps.activity_log.models import ActivityLog
from tradepilot_apps.common.models import ComplianceStatus, ScoreDimension
from tradepilot_apps.companies.models import Company
from tradepilot_apps.companies.tests.api_base import CompaniesApiTestCase
from tradepilot_apps.evidence.models import EvidenceClaim
from tradepilot_apps.evidence.services.profile_service import ProfileService
from tradepilot_apps.evidence.tests.factories import make_claim, make_definition, make_source
from tradepilot_apps.scoring.models import ConfigStatus, OpportunityScore, ScoringConfig
from tradepilot_apps.scoring.tests.base import even_weights

CONFIG_KEYS = {"configId", "version", "status", "weights", "formulaDescription", "priorityThresholds", "minimumDataRules",
               "approvedById", "approvedByName", "approvedAt", "createdAt", "updatedAt"}
SCORE_KEYS = {"scoreId", "companyId", "companyName", "configId", "configVersion", "researchRunId", "overallScore", "priorityTier",
              "explanation", "scoredByType", "scoredByName", "recommendedProduct",
              "recommendedNextAction", "pitchAngle", "computedAt", "createdAt"}
COMPONENT_KEYS = {"dimension", "value", "insufficientDataReason", "rationale", "weightUsed", "evidenceClaimIds"}


class ScoringApiTestCase(CompaniesApiTestCase):
    """Signed in as SALES, who created `self.company`. The configs and values here are synthetic."""

    def setUp(self) -> None:
        super().setUp()
        self.company = self.make_company("Park Life Designs")

    def draft(self, version: int = 1, **fields) -> ScoringConfig:
        values = {"version": version, "weights": even_weights(), "formula_description": "Synthetic test formula", "priority_thresholds": {"HIGH": 70, "MEDIUM": 40}}
        return ScoringConfig.objects.create(**{**values, **fields})

    def active(self, version: int = 1) -> ScoringConfig:
        return ScoringConfig.activate(self.draft(version).pk, self.admin)

    def know(self, key: str, value="x", source=None, company: Company | None = None):
        definition = make_definition(key)
        source = source or make_source()
        claim = make_claim(company or self.company, definition, value, source=source, source_type=source.source_type)
        ProfileService.refresh(company or self.company, definition)
        return claim

    def activate(self, config: ScoringConfig):
        return self.put("scoring-config-activate", {"config_id": config.pk})

    def score(self, company: Company | None = None):
        return self.post("scoring-score-create", {"company_id": (company or self.company).pk})


class ScoringAccessTests(ScoringApiTestCase):
    ROUTES = (("scoring-config-get", "get"), ("scoring-config-get-all", "get"), ("scoring-config-activate", "put"),
              ("scoring-score-create", "post"), ("scoring-score-get", "get"), ("scoring-score-get-all", "get"))

    def test_every_route_needs_a_signed_in_user(self) -> None:
        self.sign_out()
        for name, method in self.ROUTES:
            with self.subTest(route=name):
                self.assertEqual(getattr(self.client, method)(reverse(name)).status_code, 401)

    def test_each_route_answers_only_its_own_verb(self) -> None:
        wrong = {"get": "post", "put": "get", "post": "get"}
        for name, method in self.ROUTES:
            with self.subTest(route=name):
                self.sign_in_as("admin@example.com")  # an ADMIN-only route would answer 403 to anyone else before the verb is checked
                self.assertEqual(getattr(self.client, wrong[method])(reverse(name)).status_code, 405)


class ConfigReadTests(ScoringApiTestCase):
    def test_a_config_is_returned_with_everything_a_reader_needs(self) -> None:
        config = self.active()
        data = self.get("scoring-config-get", config_id=config.pk).json()["data"]
        self.assertEqual(set(data), CONFIG_KEYS)
        self.assertEqual((data["version"], data["status"], data["approvedByName"], data["approvedById"]), (1, "ACTIVE", "Admin", self.admin.pk))
        self.assertEqual(sum(data["weights"].values()), 100)
        self.assertEqual(set(data["weights"]), set(ScoreDimension.values))
        self.assertEqual(data["priorityThresholds"], {"HIGH": 70, "MEDIUM": 40})

    def test_a_draft_has_no_approver_yet(self) -> None:
        data = self.get("scoring-config-get", config_id=self.draft().pk).json()["data"]
        self.assertEqual((data["status"], data["approvedById"], data["approvedByName"], data["approvedAt"]), ("DRAFT", None, None, None))

    def test_a_missing_config_is_404_and_a_bad_id_is_400(self) -> None:
        self.assertEqual(self.get("scoring-config-get", config_id=999).status_code, 404)
        self.assertEqual(self.get("scoring-config-get", config_id=0).status_code, 400)
        self.assertEqual(self.get("scoring-config-get").status_code, 400)

    def test_the_list_is_newest_version_first_and_can_be_filtered_by_status(self) -> None:
        self.draft(1), self.draft(2), self.draft(3)
        ScoringConfig.activate(ScoringConfig.objects.get(version=2).pk, self.admin)
        rows = self.get("scoring-config-get-all").json()["data"]
        self.assertEqual([row["version"] for row in rows["data"]], [3, 2, 1])
        self.assertEqual(rows["totalCount"], 3)
        active = self.get("scoring-config-get-all", status="ACTIVE").json()["data"]["data"]
        self.assertEqual([row["version"] for row in active], [2])
        self.assertEqual(self.get("scoring-config-get-all", status="").json()["data"]["totalCount"], 3)  # a blank box is 'not sent'
        self.assertEqual(self.get("scoring-config-get-all", status="LIVE").status_code, 400)

    def test_columns_can_be_chosen_and_an_unknown_one_is_refused(self) -> None:
        self.draft()
        row = self.get("scoring-config-get-all", values="version,status").json()["data"]["data"][0]
        self.assertEqual(set(row), {"version", "status"})
        self.assertEqual(self.get("scoring-config-get-all", values="password").status_code, 400)


class ActivateConfigTests(ScoringApiTestCase):
    def test_an_admin_activates_a_draft_and_is_the_approver(self) -> None:
        config = self.draft()
        self.sign_in_as("admin@example.com")
        response = self.activate(config)
        self.assertEqual(response.status_code, 200, response.content)
        data = response.json()["data"]
        self.assertEqual((data["status"], data["approvedById"], data["approvedByName"]), ("ACTIVE", self.admin.pk, "Admin"))
        self.assertIsNotNone(data["approvedAt"])
        self.assertEqual(ScoringConfig.get_active().pk, config.pk)

    def test_the_approver_is_the_admin_who_asked_not_another_admin(self) -> None:
        from tradepilot_apps.accounts.models import User, UserRole
        from tradepilot_apps.accounts.tests.base import PASSWORD

        User.objects.create_user("second.admin@example.com", PASSWORD, name="Second Admin", role=UserRole.ADMIN)
        config = self.draft()
        self.sign_in_as("second.admin@example.com")
        data = self.activate(config).json()["data"]
        self.assertEqual(data["approvedByName"], "Second Admin")
        self.assertNotEqual(data["approvedById"], self.admin.pk)

    def test_nobody_else_can_activate(self) -> None:
        config = self.draft()
        for email in ("sales@example.com", "manager@example.com"):
            with self.subTest(person=email):
                self.sign_in_as(email)
                self.assertEqual(self.activate(config).status_code, 403)
        self.assertIsNone(ScoringConfig.get_active())
        self.assertEqual(ScoringConfig.objects.get().status, ConfigStatus.DRAFT)

    def test_a_new_activation_retires_the_one_that_was_active(self) -> None:
        first, second = self.active(1), self.draft(2)
        self.sign_in_as("admin@example.com")
        self.assertEqual(self.activate(second).status_code, 200)
        first.refresh_from_db()
        self.assertEqual((first.status, ScoringConfig.get_active().pk), (ConfigStatus.RETIRED, second.pk))
        self.assertEqual(ScoringConfig.objects.filter(status=ConfigStatus.ACTIVE).count(), 1)

    def test_only_a_draft_can_be_activated(self) -> None:
        active, retired_source = self.active(1), self.draft(2)
        self.sign_in_as("admin@example.com")
        again = self.activate(active)
        self.assertEqual(again.status_code, 409)
        self.assertIn("DRAFT", again.json()["message"])
        self.activate(retired_source)
        self.assertEqual(self.activate(active).status_code, 409)  # v1 is RETIRED now
        self.assertEqual(ScoringConfig.get_active().pk, retired_source.pk)

    def test_a_config_that_is_not_ready_is_refused_and_the_active_one_stays(self) -> None:
        current = self.active(1)
        bad_weights = self.draft(2, weights={dimension: 10 for dimension in ScoreDimension.values})  # adds up to 110
        no_formula = self.draft(3, formula_description="  ")
        self.sign_in_as("admin@example.com")
        for config, words in ((bad_weights, "add up to 100"), (no_formula, "formula description")):
            with self.subTest(config=config.version):
                response = self.activate(config)
                self.assertEqual(response.status_code, 409, response.content)
                self.assertIn(words, response.json()["message"])
        self.assertEqual(ScoringConfig.get_active().pk, current.pk)
        self.assertEqual(ScoringConfig.objects.get(version=2).status, ConfigStatus.DRAFT)

    def test_a_missing_config_is_404_and_a_bad_body_is_400(self) -> None:
        self.sign_in_as("admin@example.com")
        self.assertEqual(self.put("scoring-config-activate", {"config_id": 999}).status_code, 404)
        self.assertEqual(self.put("scoring-config-activate", {}).status_code, 400)
        self.assertEqual(self.put("scoring-config-activate", {"config_id": "abc"}).status_code, 400)

    def test_the_activation_is_on_the_activity_log_with_the_admin_and_field_names_only(self) -> None:
        config = self.draft()
        self.sign_in_as("admin@example.com")
        self.activate(config)
        entries = ActivityLog.objects.filter(model="ScoringConfig", user=self.admin)
        self.assertEqual(entries.count(), 1)
        entry = entries.get()
        self.assertEqual((entry.action, entry.details["id"], entry.method), ("Update", config.pk, "PUT"))
        self.assertIn("status", entry.details["fields"])
        self.assertNotIn("Synthetic test formula", str(entry.details))


class CreateScoreTests(ScoringApiTestCase):
    def test_without_an_active_config_nothing_is_scored(self) -> None:
        self.draft()
        response = self.score()
        self.assertEqual(response.status_code, 409)
        self.assertIn("ACTIVE", response.json()["message"])
        self.assertEqual(OpportunityScore.objects.count(), 0)

    def test_a_company_with_no_data_gets_a_score_with_no_number_not_a_zero(self) -> None:
        self.active()
        data = self.score().json()["data"]
        self.assertEqual((data["overallScore"], data["priorityTier"], data["scoredByType"]), (None, None, "SYSTEM"))
        self.assertEqual(len(data["components"]), 11)
        self.assertTrue(all(c["value"] is None and c["insufficientDataReason"] for c in data["components"]))

    def test_a_scored_company_has_components_with_reasons_weights_and_claims(self) -> None:
        config = self.active()
        claims = [self.know(key) for key in ("company.business_type", "company.business_model", "company.country", "company.city")]
        response = self.score()
        self.assertEqual(response.status_code, 201, response.content)
        data = response.json()["data"]
        self.assertEqual(set(data), SCORE_KEYS | {"components"})
        self.assertEqual((data["companyId"], data["configId"], data["configVersion"], data["companyName"]), (self.company.pk, config.pk, 1, "Park Life Designs"))
        self.assertEqual(data["scoredByType"], "SYSTEM")
        self.assertIsNotNone(data["overallScore"])
        self.assertIn("not commercial fit", data["explanation"])
        self.assertEqual([c["dimension"] for c in data["components"]], sorted(ScoreDimension.values))
        fit = next(c for c in data["components"] if c["dimension"] == ScoreDimension.COMPANY_FIT)
        self.assertEqual(set(fit), COMPONENT_KEYS)
        self.assertIsNotNone(fit["value"])
        self.assertTrue(fit["rationale"])
        self.assertIsNotNone(fit["weightUsed"])
        self.assertTrue(set(fit["evidenceClaimIds"]) <= {c.pk for c in claims} and fit["evidenceClaimIds"])
        self.assertAlmostEqual(sum(c["weightUsed"] for c in data["components"] if c["weightUsed"] is not None), 100, delta=0.1)

    def test_each_request_makes_a_new_score_and_the_old_one_stays(self) -> None:
        self.active()
        self.know("company.business_model")
        first, second = self.score().json()["data"]["scoreId"], self.score().json()["data"]["scoreId"]
        self.assertNotEqual(first, second)
        self.assertEqual(OpportunityScore.objects.filter(company=self.company).count(), 2)

    def test_the_priority_tier_follows_the_thresholds_of_the_active_config(self) -> None:
        self.active()
        self.know("company.business_model")
        data = self.score().json()["data"]
        self.assertEqual(data["priorityTier"], "LOW" if data["overallScore"] < 40 else "MEDIUM" if data["overallScore"] < 70 else "HIGH")

    def test_who_may_score(self) -> None:
        self.active()
        self.sign_in_as("other.sales@example.com")
        self.assertEqual(self.score().status_code, 403)  # not the creator, not the sales owner
        self.assertEqual(OpportunityScore.objects.count(), 0)
        for email in ("manager@example.com", "admin@example.com"):
            with self.subTest(person=email):
                self.sign_in_as(email)
                self.assertEqual(self.score().status_code, 201)
        owned = self.make_company("Owned Co", owner_id=self.other_sales.pk)
        self.sign_in_as("other.sales@example.com")
        self.assertEqual(self.score(owned).status_code, 201)  # the sales owner may

    def test_a_missing_or_deactivated_company_is_404_and_a_bad_body_is_400(self) -> None:
        self.active()
        self.assertEqual(self.post("scoring-score-create", {"company_id": 99999}).status_code, 404)
        gone = self.make_company("Gone Co")
        Company.remove(gone.pk)
        self.assertEqual(self.score(gone).status_code, 404)
        self.assertEqual(self.post("scoring-score-create", {}).status_code, 400)
        self.assertEqual(OpportunityScore.objects.count(), 0)

    def test_scoring_writes_nothing_but_the_score_and_never_names_the_company_in_the_log(self) -> None:
        self.active()
        self.know("company.business_model")
        claims_before = EvidenceClaim.objects.filter(company=self.company).count()
        with self.assertLogs("tradepilot_apps.scoring", level="INFO") as logs:
            self.score()
        self.assertNotIn("Park Life", "\n".join(logs.output))
        self.assertEqual(EvidenceClaim.objects.filter(company=self.company).count(), claims_before)


class ReadScoreTests(ScoringApiTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.active()

    def test_a_score_is_read_back_with_its_components(self) -> None:
        self.know("company.business_model")
        made = self.score().json()["data"]
        read = self.get("scoring-score-get", score_id=made["scoreId"]).json()["data"]
        self.assertEqual(read, made)

    def test_a_missing_score_or_one_of_a_deactivated_company_is_404(self) -> None:
        made = self.score().json()["data"]
        self.assertEqual(self.get("scoring-score-get", score_id=99999).status_code, 404)
        Company.remove(self.company.pk)
        self.assertEqual(self.get("scoring-score-get", score_id=made["scoreId"]).status_code, 404)
        self.assertEqual(self.get("scoring-score-get-all").json()["data"]["totalCount"], 0)

    def test_a_claim_whose_source_became_restricted_is_no_longer_named(self) -> None:
        public, later = make_source(), make_source("NEWS_PRESS")
        self.know("company.business_model", source=public)
        hidden = self.know("company.business_type", source=later)
        made = self.score().json()["data"]
        named = {pk for c in made["components"] for pk in c["evidenceClaimIds"]}
        self.assertIn(hidden.pk, named)
        later.compliance_status = ComplianceStatus.RESTRICTED
        later.save()
        read = self.get("scoring-score-get", score_id=made["scoreId"]).json()["data"]
        self.assertNotIn(hidden.pk, {pk for c in read["components"] for pk in c["evidenceClaimIds"]})
        self.assertTrue({pk for c in read["components"] for pk in c["evidenceClaimIds"]})  # the public claim is still named

    def test_the_history_is_newest_first_filterable_and_the_latest_is_one_request(self) -> None:
        other = self.make_company("Other Co")
        ids = [self.score().json()["data"]["scoreId"] for _ in range(3)]
        self.score(other)
        rows = self.get("scoring-score-get-all", company_id=self.company.pk).json()["data"]
        self.assertEqual([r["scoreId"] for r in rows["data"]], ids[::-1])
        self.assertEqual(rows["totalCount"], 3)
        latest = self.get("scoring-score-get-all", company_id=self.company.pk, limit=1).json()["data"]["data"]
        self.assertEqual([r["scoreId"] for r in latest], [ids[-1]])
        self.assertEqual(self.get("scoring-score-get-all").json()["data"]["totalCount"], 4)
        self.assertEqual(self.get("scoring-score-get-all", scored_by_type="MANUAL").json()["data"]["totalCount"], 0)
        self.assertEqual(self.get("scoring-score-get-all", priority_tier="URGENT").status_code, 400)

    def test_blank_filter_boxes_mean_not_sent(self) -> None:
        self.score()
        everything = self.get("scoring-score-get-all").json()["data"]["totalCount"]
        blanks = {"config_id": "", "priority_tier": "", "scored_by_type": ""}
        for name, value in blanks.items():
            with self.subTest(filter=name):
                response = self.get("scoring-score-get-all", **{name: value})
                self.assertEqual((response.status_code, response.json()["data"]["totalCount"]), (200, everything))

    def test_the_list_row_has_exactly_the_documented_keys_and_no_components(self) -> None:
        self.score()
        row = self.get("scoring-score-get-all").json()["data"]["data"][0]
        self.assertEqual(set(row), SCORE_KEYS)

    def test_the_list_of_a_missing_company_is_404(self) -> None:
        self.assertEqual(self.get("scoring-score-get-all", company_id=99999).status_code, 404)

    def test_scores_can_be_sorted_by_value_and_an_unknown_column_is_refused(self) -> None:
        self.assertEqual(self.get("scoring-score-get-all", sort_by="overallScore", sort_order="desc").status_code, 200)
        self.assertEqual(self.get("scoring-score-get-all", sort_by="password").status_code, 400)
        self.assertEqual(self.get("scoring-score-get-all", filter_key="company__password", filter_value="x").status_code, 400)
