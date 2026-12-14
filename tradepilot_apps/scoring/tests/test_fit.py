from tradepilot_apps.common.exceptions import BusinessRuleError
from tradepilot_apps.common.models import ComplianceStatus
from tradepilot_apps.scoring.models import ConfigStatus, FitConfig, FitScore
from tradepilot_apps.scoring.tests.test_scoring_api import ScoringApiTestCase
from tradepilot_apps.evidence.services.profile_service import ProfileService
from tradepilot_apps.evidence.tests.factories import make_claim, make_definition, make_source
from tradepilot_apps.scoring.views.fit import FitView
from tradepilot_apps.tanshu.models import TanshuCapability, TanshuProfile

WEIGHTS = {"MARKET": 30, "CATEGORY": 30, "CUSTOMER_TYPE": 15, "SIZE": 15, "PRICE": 10}
FIT_KEYS = {"fitScoreId", "companyId", "companyName", "fitConfigId", "fitConfigVersion", "overallScore", "explanation",
            "scoredById", "scoredByName", "computedAt", "createdAt", "components"}
FIT_CONFIG_KEYS = {"fitConfigId", "version", "status", "weights", "wantedBands", "wantedPricePositions", "minimumKnownCriteria",
                   "description", "approvedById", "approvedByName", "approvedAt", "createdAt", "updatedAt"}
COMPONENT_KEYS = {"criterion", "value", "insufficientDataReason", "rationale", "weightUsed", "evidenceClaimIds"}


class FitTestCase(ScoringApiTestCase):
    """Synthetic Tanshu data and fit rules; the real ones are the owner's."""

    def draft_fit(self, version: int = 1, **fields) -> FitConfig:
        values = {"version": version, "weights": WEIGHTS, "description": "Synthetic fit rules", "wanted_bands": ["51-200", "201-500"],
                  "wanted_price_positions": ["premium", "mid"], "minimum_known_criteria": 3}
        return FitConfig.objects.create(**{**values, **fields})

    def active_fit(self, version: int = 1, **fields) -> FitConfig:
        return FitConfig.activate(self.draft_fit(version, **fields).pk, self.admin)

    def tanshu(self, markets=("India", "us"), types=("Retailer",), category="Cotton towels", capability_markets=("Germany",)) -> None:
        TanshuProfile.save_fields({"target_markets": list(markets), "target_customer_types": list(types)}, self.manager.pk)
        TanshuCapability.create(category, "Bath towel", self.manager.pk, target_markets=list(capability_markets))

    def know(self, key: str, value="x", source=None, company=None):
        """Like the base helper, but a second company can reuse the field definition."""
        from tradepilot_apps.dictionary.models import FieldDefinition

        FieldDefinition.objects.filter(field_key=key).exists() or make_definition(key)
        definition = FieldDefinition.objects.get(field_key=key)
        source = source or make_source()
        claim = make_claim(company or self.company, definition, value, source=source, source_type=source.source_type)
        ProfileService.refresh(company or self.company, definition)
        return claim

    def fit(self, company=None):
        return self.post("scoring-fit-score-create", {"company_id": (company or self.company).pk})

    def rows(self, response) -> dict:
        return {c["criterion"]: c for c in response.json()["data"]["components"]}


class FitConfigTests(FitTestCase):
    def test_weights_must_name_every_criterion_and_add_up_to_100(self) -> None:
        bad = ({}, {**WEIGHTS, "EXTRA": 0}, {**WEIGHTS, "PRICE": 11}, {**WEIGHTS, "PRICE": 5},
               {"MARKET": 40, "CATEGORY": 30, "CUSTOMER_TYPE": 15, "SIZE": 15}, {**WEIGHTS, "PRICE": "x"}, {**WEIGHTS, "PRICE": -1}, {**WEIGHTS, "PRICE": True})
        for number, weights in enumerate(bad, start=50):
            with self.subTest(weights=weights):
                config = self.draft_fit(version=number, weights=weights)
                with self.assertRaises(BusinessRuleError):
                    FitConfig.activate(config.pk, self.admin)

    def test_a_config_cannot_be_active_without_a_description_or_an_admin(self) -> None:
        with self.assertRaises(BusinessRuleError):
            FitConfig.activate(self.draft_fit(description="").pk, self.admin)
        config = self.draft_fit(version=2)
        with self.assertRaises(Exception):
            FitConfig.activate(config.pk, self.manager)
        self.assertEqual(FitConfig.objects.get(pk=config.pk).status, ConfigStatus.DRAFT)

    def test_a_direct_save_cannot_make_a_config_active_without_an_admin_approver(self) -> None:
        from django.utils import timezone

        config = self.draft_fit()
        config.status, config.approved_by, config.approved_at = ConfigStatus.ACTIVE, self.manager, timezone.now()
        with self.assertRaises(BusinessRuleError):
            config.save()

    def test_unknown_bands_and_bad_lists_are_refused(self) -> None:
        with self.assertRaises(BusinessRuleError):
            self.draft_fit(wanted_bands=["51-250"])
        with self.assertRaises(BusinessRuleError):
            self.draft_fit(version=2, wanted_price_positions=["premium", ""])
        with self.assertRaises(BusinessRuleError):
            self.draft_fit(version=3, wanted_bands="51-200")

    def test_activating_retires_the_previous_one_and_an_active_one_is_frozen(self) -> None:
        first = self.active_fit(1)
        second = self.active_fit(2)
        first.refresh_from_db()
        self.assertEqual((first.status, second.status), (ConfigStatus.RETIRED, ConfigStatus.ACTIVE))
        second.wanted_bands = ["1-10"]
        with self.assertRaises(BusinessRuleError):
            second.save()
        with self.assertRaises(BusinessRuleError):
            FitConfig.activate(second.pk, self.admin)  # only a DRAFT

    def test_the_minimum_must_be_one_to_five(self) -> None:
        for minimum in (0, 6):
            with self.subTest(minimum=minimum), self.assertRaises(Exception):
                self.draft_fit(version=10 + minimum, minimum_known_criteria=minimum)

    def test_config_get_returns_the_active_one_or_a_named_one(self) -> None:
        self.assertEqual(self.get("scoring-fit-config-get").status_code, 404)  # none active
        draft = self.draft_fit(1)
        data = self.get("scoring-fit-config-get", fit_config_id=draft.pk).json()["data"]
        self.assertEqual(set(data), FIT_CONFIG_KEYS)
        self.assertEqual((data["status"], data["weights"], data["wantedBands"], data["approvedById"]), ("DRAFT", WEIGHTS, ["51-200", "201-500"], None))
        active = self.active_fit(2)
        self.assertEqual(self.get("scoring-fit-config-get").json()["data"]["fitConfigId"], active.pk)
        self.assertEqual(self.get("scoring-fit-config-get", fit_config_id=999).status_code, 404)
        self.assertEqual(self.get("scoring-fit-config-get", fit_config_id=0).status_code, 400)

    def test_activate_is_admin_only_and_works_for_an_admin(self) -> None:
        config = self.draft_fit()
        self.assertEqual(self.put("scoring-fit-config-activate", {"fit_config_id": config.pk}).status_code, 403)  # SALES
        self.sign_in_as("manager@example.com")
        self.assertEqual(self.put("scoring-fit-config-activate", {"fit_config_id": config.pk}).status_code, 403)
        self.sign_in_as("admin@example.com")
        response = self.put("scoring-fit-config-activate", {"fit_config_id": config.pk})
        self.assertEqual(response.status_code, 200, response.content)
        data = response.json()["data"]
        self.assertEqual((data["status"], data["approvedByName"]), ("ACTIVE", "Admin"))
        self.assertEqual(self.put("scoring-fit-config-activate", {"fit_config_id": config.pk}).status_code, 409)
        self.assertEqual(self.put("scoring-fit-config-activate", {"fit_config_id": 999}).status_code, 404)
        self.assertEqual(self.put("scoring-fit-config-activate", {}).status_code, 400)


class FitScoreTests(FitTestCase):
    def test_no_active_config_is_a_409_and_stores_nothing(self) -> None:
        self.draft_fit()
        self.assertEqual(self.fit().status_code, 409)
        self.assertFalse(FitScore.objects.exists())

    def test_unknown_company_and_a_stranger(self) -> None:
        self.active_fit()
        self.assertEqual(self.post("scoring-fit-score-create", {"company_id": 9999}).status_code, 404)
        self.assertEqual(self.post("scoring-fit-score-create", {}).status_code, 400)
        self.sign_in_as("other.sales@example.com")
        self.assertEqual(self.fit().status_code, 403)
        self.sign_in_as("manager@example.com")
        self.assertEqual(self.fit().status_code, 201)

    def test_a_company_with_no_data_has_no_fit_score_and_no_zeros(self) -> None:
        self.active_fit()
        response = self.fit()
        self.assertEqual(response.status_code, 201, response.content)
        data = response.json()["data"]
        self.assertEqual(set(data), FIT_KEYS)
        self.assertIsNone(data["overallScore"])
        self.assertIn("no fit score", data["explanation"])
        self.assertEqual(len(data["components"]), 5)
        for component in data["components"]:
            self.assertEqual(set(component), COMPONENT_KEYS)
            self.assertIsNone(component["value"])
            self.assertNotEqual(component["insufficientDataReason"], "")
            self.assertIsNone(component["weightUsed"])

    def test_a_full_match_scores_100_and_a_full_miss_scores_0(self) -> None:
        self.active_fit()
        self.tanshu()
        self.company = self.make_company("Match Co", country_code="IN")
        self.know("company.employee_band", "51-200")
        self.know("company.business_type", "Specialty retailer")
        self.know("product.primary_product_category", "Cotton towels")
        self.know("brand.price_positioning", "Premium")
        data = self.fit().json()["data"]
        self.assertEqual(data["overallScore"], 100, data)
        self.assertEqual({c["value"] for c in data["components"]}, {100})
        self.assertEqual(sum(c["weightUsed"] for c in data["components"]), 100)
        miss = self.make_company("Miss Co", country_code="CN")
        self.know("company.employee_band", "1-10", company=miss)
        self.know("company.business_type", "Manufacturer", company=miss)
        self.know("product.primary_product_category", "Guitars", company=miss)
        self.know("brand.price_positioning", "Budget", company=miss)
        data = self.fit(miss).json()["data"]
        self.assertEqual(data["overallScore"], 0)
        self.assertEqual({c["value"] for c in data["components"]}, {0})

    def test_the_score_is_the_weighted_average_of_known_criteria_with_weights_renormalised(self) -> None:
        self.active_fit()
        self.tanshu()
        self.company = self.make_company("Half Co", country_code="IN")  # MARKET match (30)
        self.know("company.employee_band", "1-10")  # SIZE miss (15)
        self.know("company.business_type", "Retailer")  # CUSTOMER_TYPE match (15)
        data = self.fit().json()["data"]
        rows = self.rows(self.fit())
        self.assertEqual((rows["MARKET"]["value"], rows["SIZE"]["value"], rows["CUSTOMER_TYPE"]["value"]), (100, 0, 100))
        self.assertIsNone(rows["CATEGORY"]["value"])  # nothing known about its products
        self.assertIsNone(rows["PRICE"]["value"])
        self.assertEqual(data["overallScore"], 75)  # (30 + 0 + 15) / 60 = 75
        self.assertEqual(rows["MARKET"]["weightUsed"], 50.0)
        self.assertIsNone(rows["PRICE"]["weightUsed"])

    def test_below_the_minimum_known_criteria_there_is_no_score(self) -> None:
        self.active_fit(minimum_known_criteria=4)
        self.tanshu()
        self.company = self.make_company("Few Co", country_code="IN")
        self.know("company.employee_band", "51-200")
        self.know("company.business_type", "Retailer")
        data = self.fit().json()["data"]
        self.assertIsNone(data["overallScore"])
        self.assertIn("Only 3 of 5", data["explanation"])
        self.assertIn("at least 4", data["explanation"])

    def test_a_zero_weight_criterion_is_left_out(self) -> None:
        self.active_fit(weights={**WEIGHTS, "MARKET": 0, "CATEGORY": 60}, minimum_known_criteria=1)
        self.tanshu()
        self.company = self.make_company("Zero Co", country_code="CN")  # MARKET would be a miss, but weighs nothing
        self.know("company.business_type", "Retailer")
        data = self.fit().json()["data"]
        self.assertEqual(data["overallScore"], 100)
        self.assertIsNone(self.rows(self.fit())["MARKET"]["weightUsed"])

    def test_unknown_when_tanshu_or_the_config_has_not_said_what_it_wants(self) -> None:
        self.active_fit(wanted_bands=[], wanted_price_positions=[], minimum_known_criteria=1)
        self.company = self.make_company("Data Co", country_code="IN")
        self.know("company.employee_band", "51-200")
        self.know("company.business_type", "Retailer")
        self.know("product.primary_product_category", "Cotton towels")
        self.know("brand.price_positioning", "Premium")
        rows = self.rows(self.fit())
        self.assertTrue(all(row["value"] is None for row in rows.values()))
        self.assertIn("target markets", rows["MARKET"]["insufficientDataReason"])
        self.assertIn("capabilities", rows["CATEGORY"]["insufficientDataReason"])
        self.assertIn("customer types", rows["CUSTOMER_TYPE"]["insufficientDataReason"])
        self.assertIn("bands", rows["SIZE"]["insufficientDataReason"])
        self.assertIn("price", rows["PRICE"]["insufficientDataReason"])

    def test_target_markets_that_name_no_known_country_do_not_count(self) -> None:
        self.active_fit(minimum_known_criteria=1)
        self.tanshu(markets=("Atlantis",), capability_markets=())
        self.company = self.make_company("Co", country_code="IN")
        self.assertIn("known country", self.rows(self.fit())["MARKET"]["insufficientDataReason"])

    def test_markets_come_from_the_profile_and_the_capabilities_and_may_be_codes_or_names(self) -> None:
        self.active_fit(minimum_known_criteria=1)
        self.tanshu(markets=("us",))  # the capability adds Germany
        for code, value in (("US", 100), ("DE", 100), ("IN", 0)):
            with self.subTest(code=code):
                company = self.make_company(f"Co {code}", country_code=code)
                self.assertEqual(self.rows(self.fit(company))["MARKET"]["value"], value)

    def test_a_target_market_written_as_a_country_code_counts(self) -> None:
        self.active_fit(minimum_known_criteria=1)
        self.tanshu(markets=("PK",), capability_markets=())
        company = self.make_company("Pakistani Co", country_code="PK")
        self.assertEqual(self.rows(self.fit(company))["MARKET"]["value"], 100)

    def test_a_score_needs_an_explanation_and_an_active_config(self) -> None:
        config = self.active_fit()
        with self.assertRaises(BusinessRuleError):
            FitScore.record(company_id=self.company.pk, fit_config_id=config.pk, scored_by=self.user, components=[], overall_score=None, explanation=" ")
        retired = self.active_fit(2)
        with self.assertRaises(BusinessRuleError):
            FitScore.record(company_id=self.company.pk, fit_config_id=config.pk, scored_by=self.user, components=[], overall_score=None, explanation="x")
        self.assertEqual(retired.status, ConfigStatus.ACTIVE)

    def test_a_company_without_a_country_is_unknown_for_market(self) -> None:
        self.active_fit()
        self.tanshu()
        self.assertIn("country is not known", self.rows(self.fit())["MARKET"]["insufficientDataReason"])

    def test_price_matches_a_wanted_word_inside_the_text_ignoring_case(self) -> None:
        self.active_fit(minimum_known_criteria=1)
        self.company = self.make_company("Price Co")
        self.know("brand.price_positioning", "Upper MID-range")
        self.assertEqual(self.rows(self.fit())["PRICE"]["value"], 100)

    def test_restricted_only_values_do_not_count_and_claims_are_listed(self) -> None:
        self.active_fit(minimum_known_criteria=1)
        self.company = self.make_company("Co")
        restricted = make_source(compliance_status=ComplianceStatus.RESTRICTED)
        self.know("company.employee_band", "51-200", source=restricted)
        self.assertIn("not known", self.rows(self.fit())["SIZE"]["insufficientDataReason"])
        claim = self.know("brand.price_positioning", "Premium")
        row = self.rows(self.fit())["PRICE"]
        self.assertEqual(row["evidenceClaimIds"], [claim.pk])
        later = make_source(url="https://example.com/later")
        claim2 = self.know("company.business_type", "Retailer", source=later)
        self.tanshu()
        stored = self.fit().json()["data"]["fitScoreId"]
        later.compliance_status = ComplianceStatus.RESTRICTED
        later.save()
        read = {c["criterion"]: c for c in FitView._score(stored)["components"]}
        self.assertEqual(read["CUSTOMER_TYPE"]["evidenceClaimIds"], [])  # the link stays in the database; the read hides it
        self.assertEqual(read["PRICE"]["evidenceClaimIds"], [claim.pk])
        row = [c for c in FitScore.objects.get(pk=stored).components.all() if c.criterion == "CUSTOMER_TYPE"][0]
        self.assertEqual(list(row.evidence_claims.values_list("pk", flat=True)), [claim2.pk])

    def test_scores_are_append_only(self) -> None:
        self.active_fit()
        self.fit()
        score = FitScore.objects.get()
        with self.assertRaises(BusinessRuleError):
            score.save()
        with self.assertRaises(BusinessRuleError):
            score.delete()
        with self.assertRaises(BusinessRuleError):
            score.components.first().save()
        self.fit()
        self.assertEqual(FitScore.objects.count(), 2)

    def test_the_fit_score_never_touches_the_opportunity_score(self) -> None:
        from tradepilot_apps.scoring.models import OpportunityScore

        self.active_fit()
        self.fit()
        self.assertFalse(OpportunityScore.objects.exists())

    def test_list_is_newest_first_filters_and_hides_inactive_companies(self) -> None:
        self.active_fit()
        self.fit()
        self.fit()
        other = self.make_company("Other")
        self.fit(other)
        rows = self.get("scoring-fit-score-get-all", company_id=self.company.pk).json()["data"]
        self.assertEqual(rows["totalCount"], 2)
        ids = [row["fitScoreId"] for row in rows["data"]]
        self.assertEqual(ids, sorted(ids, reverse=True))
        self.assertEqual(self.get("scoring-fit-score-get-all", company_id=self.company.pk, limit=1).json()["data"]["data"][0]["fitScoreId"], ids[0])
        self.assertEqual(self.get("scoring-fit-score-get-all", company_id=9999).status_code, 404)
        self.assertEqual(self.get("scoring-fit-score-get-all", fit_config_id="x").status_code, 400)
        row = self.get("scoring-fit-score-get-all", values="overallScore,companyName", company_id=other.pk).json()["data"]["data"][0]
        self.assertEqual(set(row), {"overallScore", "companyName"})
        self.assertEqual(self.get("scoring-fit-score-get-all", values="password").status_code, 400)
        Company = type(other)
        Company.objects.filter(pk=other.pk).update(is_active=False)
        self.assertEqual(self.get("scoring-fit-score-get-all").json()["data"]["totalCount"], 2)

    def test_signed_out_is_401(self) -> None:
        self.sign_out()
        for name, call in (("scoring-fit-config-get", self.get), ("scoring-fit-score-get-all", self.get)):
            self.assertEqual(call(name).status_code, 401)
        self.assertEqual(self.post("scoring-fit-score-create", {"company_id": 1}).status_code, 401)
        self.assertEqual(self.put("scoring-fit-config-activate", {"fit_config_id": 1}).status_code, 401)

    def test_the_creating_request_is_written_to_the_activity_log(self) -> None:
        from tradepilot_apps.activity_log.models import ActivityLog

        self.active_fit()
        self.fit()
        self.assertTrue(ActivityLog.objects.filter(model="FitScore", action="Create").exists())
