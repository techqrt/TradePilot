from django.urls import reverse

from tradepilot_apps.scoring.models import OpportunityScore, ScoringConfig
from tradepilot_apps.scoring.tests.base import ScoringTestCase, even_weights


class ScoringAdminTests(ScoringTestCase):
    def test_a_draft_is_activated_by_the_admin_action(self) -> None:
        config = self.make_config()
        self.client.force_login(self.admin)
        response = self.client.post(reverse("admin:scoring_scoringconfig_changelist"), {
            "action": "activate_selected", "_selected_action": [config.pk]})
        self.assertEqual(response.status_code, 302)
        config.refresh_from_db()
        self.assertEqual((config.status, config.approved_by), ("ACTIVE", self.admin))

    def test_a_bad_draft_is_reported_not_activated(self) -> None:
        config = self.make_config(weights={})
        self.client.force_login(self.admin)
        response = self.client.post(reverse("admin:scoring_scoringconfig_changelist"), {
            "action": "activate_selected", "_selected_action": [config.pk]}, follow=True)
        self.assertContains(response, "exactly one entry per dimension")
        self.assertEqual(ScoringConfig.objects.get().status, "DRAFT")

    def test_the_status_cannot_be_typed_into_the_form(self) -> None:
        config = self.make_config()
        self.client.force_login(self.admin)
        response = self.client.get(reverse("admin:scoring_scoringconfig_change", args=[config.pk]))
        self.assertNotIn("status", response.context["adminform"].form.fields)
        self.client.post(reverse("admin:scoring_scoringconfig_change", args=[config.pk]), {
            "version": 1, "weights": "{}", "formula_description": "f", "status": "ACTIVE"})
        self.assertEqual(ScoringConfig.objects.get().status, "DRAFT")

    def test_an_activated_config_is_read_only_in_the_form(self) -> None:
        config = self.make_active_config()
        self.client.force_login(self.admin)
        response = self.client.get(reverse("admin:scoring_scoringconfig_change", args=[config.pk]))
        self.assertEqual(set(response.context["adminform"].form.fields), set())

    def test_scores_and_recommendations_are_read_only_and_configs_are_not_deletable(self) -> None:
        config = self.make_active_config()
        self.client.force_login(self.admin)
        for model in ("opportunityscore", "opportunityscorecomponent", "productopportunity"):
            with self.subTest(model=model):
                self.assertEqual(self.client.get(reverse(f"admin:scoring_{model}_changelist")).status_code, 200)
                self.assertEqual(self.client.get(reverse(f"admin:scoring_{model}_add")).status_code, 403)
        self.assertEqual(self.client.get(reverse("admin:scoring_scoringconfig_delete", args=[config.pk])).status_code, 403)
        self.assertEqual(OpportunityScore.objects.count(), 0)

    def test_the_default_weights_helper_is_valid(self) -> None:
        self.assertEqual(sum(even_weights().values()), 100)
