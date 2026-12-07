import csv
from io import StringIO
from pathlib import Path

from django.core.management import CommandError, call_command

from tradepilot_apps.common.exceptions import BusinessRuleError, NotFoundError
from tradepilot_apps.common.models import ScoreDimension
from tradepilot_apps.dictionary.models import FieldDefinition
from tradepilot_apps.evidence.models import ProfileField
from tradepilot_apps.evidence.services.profile_service import ProfileService
from tradepilot_apps.evidence.tests.factories import make_claim, make_definition, make_source
from tradepilot_apps.notes_actions.models import Action
from tradepilot_apps.scoring.models import OpportunityScore, ScoringConfig
from tradepilot_apps.scoring.services import coverage_rules as rules
from tradepilot_apps.scoring.services.scoring_engine import ScoringEngine
from tradepilot_apps.scoring.tests.base import ScoringTestCase

DRAFT_CSV = Path(__file__).resolve().parents[2] / "dictionary" / "data" / "field_dictionary_draft.csv"


class RulesAgreeWithTheDictionaryTests(ScoringTestCase):
    def test_every_input_key_is_a_real_dictionary_field(self) -> None:
        keys = {row["field_key"] for row in csv.DictReader(open(DRAFT_CSV, newline=""))}
        used = {key for inputs in rules.INPUTS.values() for key in inputs}
        self.assertEqual(sorted(used - keys), [])

    def test_every_dimension_is_covered_exactly_once(self) -> None:
        special = {ScoreDimension.EXISTING_RELATIONSHIP_STRENGTH, ScoreDimension.DATA_EVIDENCE_CONFIDENCE}
        self.assertEqual(set(rules.INPUTS) | special, set(ScoreDimension.values))
        self.assertTrue(set(rules.INPUTS).isdisjoint(special))

    def test_no_input_is_a_derived_score_or_a_sales_field(self) -> None:
        owners = {row["field_key"]: row["owner_type"] for row in csv.DictReader(open(DRAFT_CSV, newline=""))}
        self.assertEqual({owners[key] for inputs in rules.INPUTS.values() for key in inputs}, {"RESEARCH"})


class EngineTestCase(ScoringTestCase):
    def setUp(self) -> None:
        self.defs = {}

    def known(self, key: str, value="x", *, verified: bool = False, source=None):
        """Gives the company a value for a dictionary key."""
        definition = self.defs.get(key) or FieldDefinition.get_live(key) or make_definition(key)
        self.defs[key] = definition
        source = source or make_source()
        status = "VERIFIED" if verified else "UNVERIFIED"
        make_claim(self.company, definition, value, status=status, source=source, source_type=source.source_type)
        ProfileService.refresh(self.company, definition)

    def config(self, **fields) -> ScoringConfig:
        return ScoringConfig.activate(self.make_config(1, **fields).pk, self.admin)

    def component(self, score: OpportunityScore, dimension: str):
        return score.components.get(dimension=dimension)


class OverallScoreTests(EngineTestCase):
    def test_no_active_config_means_no_score(self) -> None:
        with self.assertRaises(BusinessRuleError):
            ScoringEngine.score_company(self.company.pk)
        self.assertEqual(OpportunityScore.objects.count(), 0)

    def test_a_missing_company_is_not_found(self) -> None:
        self.config()
        with self.assertRaises(NotFoundError):
            ScoringEngine.score_company(99999)

    def test_an_empty_company_gets_no_overall_score_and_eleven_reasons(self) -> None:
        self.config()
        score = ScoringEngine.score_company(self.company.pk)
        self.assertIsNone(score.overall_score)
        self.assertIsNone(score.priority_tier)
        self.assertEqual(score.components.count(), 11)
        self.assertTrue(all(c.value is None and c.insufficient_data_reason for c in score.components.all()))
        self.assertEqual(score.scored_by_type, "SYSTEM")

    def test_a_dimension_value_is_coverage_weighted_by_status(self) -> None:
        self.config(minimum_data_rules={"minimum_known_dimensions": 1})
        self.known("company.business_type")                       # UNVERIFIED 0.3
        self.known("company.country", verified=True)              # VERIFIED 1.0
        score = ScoringEngine.score_company(self.company.pk)
        fit = self.component(score, "COMPANY_FIT")
        self.assertEqual(fit.value, round((0.3 + 1.0) / 6 * 100))   # six inputs, two known
        self.assertIn("2 of 6", fit.rationale)
        self.assertIn("missing: company.business_model", fit.rationale)

    def test_the_explanation_names_fields_and_dimensions_the_way_people_read_them(self) -> None:
        self.config(minimum_data_rules={"minimum_known_dimensions": 1})
        for key, label in (("company.country", "Country"), ("company.business_model", "Business model"), ("product.product_categories", "Product categories")):
            self.defs[key] = FieldDefinition.get_live(key) or make_definition(key)
            FieldDefinition.objects.filter(pk=self.defs[key].pk).update(label=label)
        self.known("company.business_type")                       # no label row of its own: shown as written
        score = ScoringEngine.score_company(self.company.pk)
        rationale = self.component(score, "COMPANY_FIT").rationale
        self.assertIn("missing: ", rationale)
        self.assertIn("Business model", rationale)
        self.assertNotIn("company.business_model", rationale)
        self.assertIn("Country", rationale)
        self.assertIn("Company Fit", score.explanation)
        self.assertIn("Product Fit", score.explanation)           # in the "No data" list
        self.assertNotIn("COMPANY_FIT", score.explanation)
        self.assertNotIn("_FIT", score.explanation)
        self.assertIn("Highest: Data Evidence Confidence 30, Company Fit 5", score.explanation)
        reason = self.component(score, "PRODUCT_FIT").insufficient_data_reason
        self.assertIn("Product categories", reason)
        self.assertNotIn("product.product_categories", reason)

    def test_the_explanation_without_an_overall_score_also_uses_readable_names(self) -> None:
        self.config(minimum_data_rules={"minimum_known_dimensions": 5})
        self.known("company.country")
        explanation = ScoringEngine.score_company(self.company.pk).explanation
        self.assertIn("no overall score", explanation)
        self.assertIn("Product Fit", explanation)
        self.assertNotIn("_FIT", explanation)

    def test_a_component_cites_the_claims_behind_it(self) -> None:
        self.config()
        self.known("company.country")
        score = ScoringEngine.score_company(self.company.pk)
        claim_ids = set(self.component(score, "COMPANY_FIT").evidence_claims.values_list("pk", flat=True))
        profile = ProfileField.objects.get(company=self.company, field_definition__field_key="company.country")
        self.assertEqual(claim_ids, set(profile.selected_claims.values_list("pk", flat=True)))
        self.assertTrue(claim_ids)

    def test_the_overall_is_the_weighted_average_of_known_dimensions_with_weights_renormalised(self) -> None:
        self.config(minimum_data_rules={"minimum_known_dimensions": 2})
        for key in rules.INPUTS[ScoreDimension.COMPANY_FIT]:
            self.known(key, verified=True)                         
        self.known("brand.sustainability_positioning")            # SUSTAINABILITY_FIT = 0.3 / 2 = 15
        score = ScoringEngine.score_company(self.company.pk)
        weights = ScoringConfig.get_active().weights
        w1, w2 = weights["COMPANY_FIT"], weights["SUSTAINABILITY_FIT"]
        # DATA_EVIDENCE_CONFIDENCE is also known (all researched fields have a status), so it joins the average.
        confidence = self.component(score, "DATA_EVIDENCE_CONFIDENCE").value
        w3 = weights["DATA_EVIDENCE_CONFIDENCE"]
        fit = self.component(score, "COMPANY_FIT").value   # business model needs three source categories, so < 100
        self.assertEqual(self.component(score, "SUSTAINABILITY_FIT").value, 15)
        expected = round((fit * w1 + 15 * w2 + confidence * w3) / (w1 + w2 + w3))
        self.assertEqual(score.overall_score, expected)
        used = [c.weight_used for c in score.components.all() if c.value is not None]
        self.assertAlmostEqual(float(sum(used)), 100.0, places=1)
        self.assertTrue(all(c.weight_used is None for c in score.components.all() if c.value is None))
        self.assertIn("Overall", score.explanation)
        self.assertIn("not commercial fit", score.explanation)

    def test_below_the_minimum_known_dimensions_there_is_no_overall_score(self) -> None:
        self.config(minimum_data_rules={"minimum_known_dimensions": 6})
        self.known("company.country")
        score = ScoringEngine.score_company(self.company.pk)
        self.assertIsNone(score.overall_score)
        self.assertIsNone(score.priority_tier)
        self.assertIn("at least 6", score.explanation)
        self.assertEqual(self.component(score, "COMPANY_FIT").value, 5)   # the dimension values are still stored

    def test_the_tier_follows_the_thresholds(self) -> None:
        self.config(priority_thresholds={"HIGH": 70, "MEDIUM": 40}, minimum_data_rules={"minimum_known_dimensions": 1})
        for dimension, keys in rules.INPUTS.items():
            for key in keys:
                self.known(key, verified=True)
        score = ScoringEngine.score_company(self.company.pk)
        self.assertEqual((score.overall_score, score.priority_tier), (98, "HIGH"))

    def test_tiers_stay_empty_without_thresholds(self) -> None:
        self.config(minimum_data_rules={"minimum_known_dimensions": 1})
        self.known("company.country", verified=True)
        score = ScoringEngine.score_company(self.company.pk)
        self.assertIsNotNone(score.overall_score)
        self.assertIsNone(score.priority_tier)

    def test_medium_and_low_tiers(self) -> None:
        self.config(priority_thresholds={"HIGH": 70, "MEDIUM": 40}, minimum_data_rules={"minimum_known_dimensions": 1})
        self.known("company.country", verified=True)            # COMPANY_FIT 17, DATA_EVIDENCE_CONFIDENCE 100
        score = ScoringEngine.score_company(self.company.pk)
        weights = ScoringConfig.get_active().weights
        w1, w2 = weights["COMPANY_FIT"], weights["DATA_EVIDENCE_CONFIDENCE"]
        self.assertEqual(score.overall_score, round((17 * w1 + 100 * w2) / (w1 + w2)))
        self.assertEqual(score.priority_tier, "MEDIUM")

    def test_each_run_stores_a_new_score_and_keeps_the_old_one(self) -> None:
        self.config()
        ScoringEngine.score_company(self.company.pk)
        ScoringEngine.score_company(self.company.pk)
        self.assertEqual(OpportunityScore.objects.filter(company=self.company).count(), 2)


class WeightingEdgeTests(EngineTestCase):
    def weights(self, **changes) -> dict:
        weights = {dimension: 5 for dimension in ScoreDimension.values}
        weights.update(changes)
        return weights

    def test_unequal_weights_are_renormalised_over_the_known_dimensions(self) -> None:
        self.config(weights=self.weights(COMPANY_FIT=50), minimum_data_rules={"minimum_known_dimensions": 1})
        self.known("company.country", verified=True)
        score = ScoringEngine.score_company(self.company.pk)
        fit, confidence = self.component(score, "COMPANY_FIT"), self.component(score, "DATA_EVIDENCE_CONFIDENCE")
        self.assertEqual(score.overall_score, round((fit.value * 50 + confidence.value * 5) / 55))
        self.assertEqual(float(fit.weight_used), round(50 * 100 / 55, 2))

    def test_a_dimension_with_weight_zero_is_not_used(self) -> None:
        weights = self.weights(COMPANY_FIT=68, SUSTAINABILITY_FIT=0, DATA_EVIDENCE_CONFIDENCE=0)
        weights.update({d: 4 for d in weights if d not in ("COMPANY_FIT", "SUSTAINABILITY_FIT", "DATA_EVIDENCE_CONFIDENCE")})
        self.config(weights=weights, minimum_data_rules={"minimum_known_dimensions": 1})
        self.known("company.country", verified=True)
        self.known("brand.sustainability_positioning")
        score = ScoringEngine.score_company(self.company.pk)
        self.assertEqual(score.overall_score, self.component(score, "COMPANY_FIT").value)
        self.assertIsNone(self.component(score, "SUSTAINABILITY_FIT").weight_used)
        self.assertEqual(self.component(score, "SUSTAINABILITY_FIT").value, 15)

    def test_tier_cut_offs_are_inclusive(self) -> None:
        for name in ("company.business_type", "company.business_model", "company.estimated_company_size",
                     "company.estimated_annual_revenue", "company.country", "company.city"):
            self.known(name, verified=True)
        high = ScoringConfig.activate(self.make_config(1, priority_thresholds={"HIGH": 99, "MEDIUM": 40}, minimum_data_rules={"minimum_known_dimensions": 1}).pk, self.admin)
        score = ScoringEngine.score_company(self.company.pk)
        edge = score.overall_score
        self.assertLess(edge, 99)
        self.assertEqual(score.priority_tier, "MEDIUM")
        ScoringConfig.activate(self.make_config(2, priority_thresholds={"HIGH": edge, "MEDIUM": 40}, minimum_data_rules={"minimum_known_dimensions": 1}).pk, self.admin)
        self.assertEqual(ScoringEngine.score_company(self.company.pk).priority_tier, "HIGH")
        ScoringConfig.activate(self.make_config(3, priority_thresholds={"HIGH": 100, "MEDIUM": edge}, minimum_data_rules={"minimum_known_dimensions": 1}).pk, self.admin)
        self.assertEqual(ScoringEngine.score_company(self.company.pk).priority_tier, "MEDIUM")
        ScoringConfig.activate(self.make_config(4, priority_thresholds={"HIGH": 100, "MEDIUM": edge + 1}, minimum_data_rules={"minimum_known_dimensions": 1}).pk, self.admin)
        self.assertEqual(ScoringEngine.score_company(self.company.pk).priority_tier, "LOW")


class RelationshipAndConfidenceTests(EngineTestCase):
    def test_a_sales_owned_value_is_not_part_of_data_confidence(self) -> None:
        self.config(minimum_data_rules={"minimum_known_dimensions": 1})
        ProfileService.set_value(self.company, self.stage, "Qualified", actor=self.admin)
        score = ScoringEngine.score_company(self.company.pk)
        self.assertIsNone(self.component(score, "DATA_EVIDENCE_CONFIDENCE").value)

    def test_relationship_strength_comes_from_what_people_did(self) -> None:
        self.config()
        self.assertIsNone(self.component(ScoringEngine.score_company(self.company.pk), "EXISTING_RELATIONSHIP_STRENGTH").value)
        Action.log_activity(self.company.pk, "EMAIL", "POSITIVE_RESPONSE", self.sales.pk, channel="EMAIL")
        value = self.component(ScoringEngine.score_company(self.company.pk), "EXISTING_RELATIONSHIP_STRENGTH")
        counted = int(value.rationale.split(" of ")[0])
        self.assertEqual(value.value, counted * 10)          # ten engagement facts are considered
        self.assertTrue(0 < value.value < 100)
        self.assertEqual(value.evidence_claims.count(), 0)          # people's work is never evidence
        self.assertIn("last contact date", value.rationale)
        self.assertNotIn("lastContactDate", value.rationale)

    def test_confidence_counts_only_researched_fields_and_shows_the_mix(self) -> None:
        self.config()
        self.known("company.country", verified=True)
        self.known("company.city")
        row = self.component(ScoringEngine.score_company(self.company.pk), "DATA_EVIDENCE_CONFIDENCE")
        self.assertEqual(row.value, round((1.0 + 0.3) / 2 * 100))
        self.assertIn("1 VERIFIED", row.rationale)
        self.assertIn("1 UNVERIFIED", row.rationale)

    def test_a_value_a_person_entered_has_no_source_and_still_counts(self) -> None:
        self.config(minimum_data_rules={"minimum_known_dimensions": 1})
        ProfileService.set_value(self.company, self.known_definition("company.country"), "IN", actor=self.admin)
        score = ScoringEngine.score_company(self.company.pk)
        self.assertEqual(self.component(score, "COMPANY_FIT").value, round(0.8 / 6 * 100))

    def known_definition(self, key: str):
        return FieldDefinition.get_live(key) or make_definition(key)

    def test_a_value_on_a_restricted_source_does_not_count(self) -> None:
        self.config(minimum_data_rules={"minimum_known_dimensions": 1})
        self.known("company.country", source=make_source("NEWS_PRESS", compliance_status="RESTRICTED"))
        score = ScoringEngine.score_company(self.company.pk)
        self.assertIsNone(self.component(score, "COMPANY_FIT").value)
        self.assertIsNone(score.overall_score)

    def test_empty_values_do_not_count(self) -> None:
        self.config()
        definition = self.marketplaces
        make_claim(self.company, definition, [])
        ProfileService.refresh(self.company, definition)
        self.assertIsNone(self.component(ScoringEngine.score_company(self.company.pk), "CHANNEL_FIT").value)

    def test_a_company_that_is_deactivated_cannot_be_scored(self) -> None:
        self.config()
        self.company.is_active = False
        self.company.save()
        with self.assertRaises(NotFoundError):
            ScoringEngine.score_company(self.company.pk)


class CommandTests(EngineTestCase):
    def run_command(self, *args) -> str:
        out = StringIO()
        call_command("score_company", *args, stdout=out)
        return out.getvalue()

    def test_it_refuses_without_an_active_config(self) -> None:
        with self.assertRaisesMessage(CommandError, "No scoring config is ACTIVE"):
            self.run_command(str(self.company.pk))

    def test_it_prints_and_stores_one_score(self) -> None:
        self.config(minimum_data_rules={"minimum_known_dimensions": 1})
        self.known("company.country", verified=True)
        text = self.run_command(str(self.company.pk))
        self.assertIn("overall", text)
        self.assertIn("COMPANY_FIT", text)
        self.assertEqual(OpportunityScore.objects.count(), 1)

    def test_an_unknown_company_is_an_error(self) -> None:
        self.config()
        with self.assertRaisesMessage(CommandError, "Company not found"):
            self.run_command("99999")
