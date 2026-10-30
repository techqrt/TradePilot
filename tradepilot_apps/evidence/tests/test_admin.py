from django.urls import reverse

from tradepilot_apps.evidence.models import EvidenceClaim, Source
from tradepilot_apps.evidence.tests.factories import make_claim, make_source
from tradepilot_apps.evidence.tests.base import EvidenceTestCase


class EvidenceAdminTests(EvidenceTestCase):
    def test_claims_conflicts_and_profile_rows_are_read_only(self) -> None:
        make_claim(self.company, self.status_field, "x")
        self.client.force_login(self.admin)
        for model in ("evidenceclaim", "conflictset", "profilefield"):
            with self.subTest(model=model):
                self.assertEqual(self.client.get(reverse(f"admin:evidence_{model}_changelist")).status_code, 200)
                self.assertEqual(self.client.get(reverse(f"admin:evidence_{model}_add")).status_code, 403)

    def test_a_claim_cannot_be_edited_or_deleted_in_the_admin(self) -> None:
        claim = make_claim(self.company, self.status_field, "x")
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(reverse("admin:evidence_evidenceclaim_delete", args=[claim.pk])).status_code, 403)
        self.client.post(reverse("admin:evidence_evidenceclaim_change", args=[claim.pk]), {"value": '"changed"'})
        self.assertEqual(EvidenceClaim.objects.get(pk=claim.pk).value, "x")

    def test_sources_can_be_added_and_reviewed_but_not_deleted(self) -> None:
        self.client.force_login(self.admin)
        response = self.client.post(reverse("admin:evidence_source_add"), {
            "source_type": "OFFICIAL_COMPANY", "title": "Example site", "url": "https://example.com", "retrieved_at_0": "2026-06-01",
            "retrieved_at_1": "12:00:00", "compliance_status": "PUBLIC_SOURCE"})
        self.assertEqual(response.status_code, 302, getattr(response, "context", None) and response.context["adminform"].form.errors)
        source = Source.objects.get()
        self.assertEqual(source.compliance_status, "PUBLIC_SOURCE")
        self.assertEqual(self.client.get(reverse("admin:evidence_source_delete", args=[source.pk])).status_code, 403)

    def test_non_admins_see_nothing(self) -> None:
        make_source()
        self.client.force_login(self.sales)
        self.assertEqual(self.client.get(reverse("admin:evidence_source_changelist")).status_code, 302)
