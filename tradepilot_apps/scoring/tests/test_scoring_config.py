from django.db import IntegrityError, transaction

from tradepilot_apps.common.exceptions import BusinessRuleError, ForbiddenError, NotFoundError
from tradepilot_apps.common.models import ScoreDimension
from tradepilot_apps.scoring.models import ConfigStatus, ScoringConfig, validate_weights
from tradepilot_apps.scoring.tests.base import ScoringTestCase, even_weights


class ValidateWeightsTests(ScoringTestCase):
    def test_a_complete_set_that_adds_to_100_is_accepted(self) -> None:
        self.assertEqual(sum(validate_weights(even_weights()).values()), 100)
        self.assertEqual(sum(validate_weights({**even_weights(), "COMPANY_FIT": 9.5, "PRODUCT_FIT": 9.5}).values()), 100)

    def test_every_dimension_exactly_once(self) -> None:
        short = even_weights()
        del short["PRICE_FIT"]
        for bad in (short, {**even_weights(), "VIBES": 0}, {}, None, [], "x"):
            with self.subTest(bad=bad), self.assertRaises(BusinessRuleError):
                validate_weights(bad)

    def test_the_total_must_be_exactly_100(self) -> None:
        for change in ({"COMPANY_FIT": 11}, {"COMPANY_FIT": 9}):
            with self.subTest(change=change), self.assertRaises(BusinessRuleError):
                validate_weights({**even_weights(), **change})

    def test_values_must_be_sensible_numbers(self) -> None:
        for bad in (True, None, [1], "many", -1, 101, float("nan"), "NaN", "Infinity"):
            with self.subTest(bad=bad), self.assertRaises(BusinessRuleError):
                validate_weights({**even_weights(), "COMPANY_FIT": bad})

    def test_float_noise_does_not_break_the_total(self) -> None:
        weights = {dimension: 0 for dimension in ScoreDimension.values}
        weights.update({"COMPANY_FIT": 0.1, "PRODUCT_FIT": 0.2, "MARKET_FIT": 99.7})
        self.assertEqual(sum(validate_weights(weights).values()), 100)


class ScoringConfigTests(ScoringTestCase):
    def test_nothing_is_active_until_someone_activates_it(self) -> None:
        self.assertEqual(ScoringConfig.objects.count(), 0)
        self.assertIsNone(ScoringConfig.get_active())
        config = self.make_config()
        self.assertEqual((config.status, config.approved_by, config.approved_at), ("DRAFT", None, None))
        self.assertIsNone(ScoringConfig.get_active())

    def test_a_draft_may_have_incomplete_weights(self) -> None:
        config = ScoringConfig.objects.create(version=9)
        self.assertEqual((config.weights, config.formula_description), ({}, ""))

    def test_versions_are_unique(self) -> None:
        self.make_config(1)
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.make_config(1)

    def test_thresholds_and_rules_are_objects_or_empty(self) -> None:
        self.assertIsNone(self.make_config(1).priority_thresholds)
        self.make_config(2, priority_thresholds={"HIGH": 70}, minimum_data_rules={"min_dimensions": 3})
        for column in ("priority_thresholds", "minimum_data_rules"):
            with self.subTest(column=column), self.assertRaises(BusinessRuleError):
                self.make_config(3, **{column: [1]})

    def test_an_admin_activates_a_valid_draft(self) -> None:
        config = ScoringConfig.activate(self.make_config().pk, self.admin)
        self.assertEqual((config.status, config.approved_by), ("ACTIVE", self.admin))
        self.assertIsNotNone(config.approved_at)
        self.assertEqual(ScoringConfig.get_active(), config)

    def test_only_an_active_admin_can_activate(self) -> None:
        config = self.make_config()
        for person in (self.manager, self.sales, None):
            with self.subTest(person=person), self.assertRaises(ForbiddenError):
                ScoringConfig.activate(config.pk, person)
        self.admin.is_active = False
        with self.assertRaises(ForbiddenError):
            ScoringConfig.activate(config.pk, self.admin)
        self.assertEqual(ScoringConfig.objects.get().status, "DRAFT")

    def test_a_bad_draft_cannot_be_activated_and_the_current_config_stays(self) -> None:
        current = self.make_active_config(1)
        for fields in ({"weights": {**even_weights(), "COMPANY_FIT": 50}}, {"weights": {}}, {"formula_description": "  "}):
            with self.subTest(fields=fields):
                draft = self.make_config(ScoringConfig.objects.count() + 1, **fields)
                with self.assertRaises(BusinessRuleError):
                    ScoringConfig.activate(draft.pk, self.admin)
        self.assertEqual(ScoringConfig.get_active(), current)

    def test_activating_a_new_one_retires_the_old_one(self) -> None:
        first = self.make_active_config(1)
        second = ScoringConfig.activate(self.make_config(2).pk, self.admin)
        first.refresh_from_db()
        self.assertEqual((first.status, second.status), ("RETIRED", "ACTIVE"))
        self.assertEqual(ScoringConfig.objects.filter(status="ACTIVE").count(), 1)

    def test_only_a_draft_can_be_activated_and_it_must_exist(self) -> None:
        active = self.make_active_config()
        with self.assertRaises(BusinessRuleError):
            ScoringConfig.activate(active.pk, self.admin)
        with self.assertRaises(NotFoundError):
            ScoringConfig.activate(99999, self.admin)

    def test_the_database_allows_only_one_active_row(self) -> None:
        self.make_active_config(1)
        other = self.make_config(2)
        with self.assertRaises(IntegrityError), transaction.atomic():
            ScoringConfig.objects.filter(pk=other.pk).update(status="ACTIVE", approved_by=self.admin, approved_at=other.created_at)

    def test_the_database_refuses_an_active_row_nobody_approved(self) -> None:
        draft = self.make_config()  # no other config is active, so only the approval rule can object
        with self.assertRaises(IntegrityError), transaction.atomic():
            ScoringConfig.objects.filter(pk=draft.pk).update(status="ACTIVE")
        with self.assertRaises(IntegrityError), transaction.atomic():
            ScoringConfig.objects.filter(pk=draft.pk).update(status="ACTIVE", approved_by=self.admin)
        ScoringConfig.objects.filter(pk=draft.pk).update(status="ACTIVE", approved_by=self.admin, approved_at=draft.created_at)

    def test_saving_as_active_directly_needs_an_admin_and_valid_content(self) -> None:
        config = self.make_config()
        config.status = "ACTIVE"
        with self.assertRaises(BusinessRuleError):  # nobody approved it
            config.save()
        config.approved_by, config.approved_at = self.manager, config.created_at
        with self.assertRaises(BusinessRuleError):  # a manager is not enough
            config.save()
        self.assertEqual(ScoringConfig.objects.get().status, "DRAFT")

    def test_an_activated_config_is_frozen_except_for_retiring(self) -> None:
        config = self.make_active_config()
        for column, value in (("weights", {**even_weights(), "COMPANY_FIT": 9, "PRODUCT_FIT": 10}), ("formula_description", "changed"),
                              ("priority_thresholds", {"HIGH": 1}), ("minimum_data_rules", {"x": 1}), ("version", 7)):
            with self.subTest(column=column):
                setattr(config, column, value)
                with self.assertRaises(BusinessRuleError):
                    config.save()
                config.refresh_from_db()
        with self.assertRaises(BusinessRuleError):
            config.status = "DRAFT"
            config.save()
        config.refresh_from_db()
        config.status = "RETIRED"
        config.save()
        config.status = "ACTIVE"
        with self.assertRaises(BusinessRuleError):
            config.save()
