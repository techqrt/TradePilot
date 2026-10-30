from django.urls import reverse
from django.utils import timezone

from tradepilot_apps.common.models import SourceType

from tradepilot_apps.evidence.models import ConflictSet, EvidenceClaim, ProfileField, Source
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


class ConflictDecisionAdminTests(EvidenceTestCase):
    def setUp(self) -> None:
        self.retailer = make_claim(self.company, self.status_field, "Retailer")
        self.wholesaler = make_claim(self.company, self.status_field, "Wholesaler", source_type=SourceType.NEWS_PRESS)
        self.conflict = ConflictSet.objects.create(company=self.company, field_definition=self.status_field)
        EvidenceClaim.objects.filter(pk__in=[self.retailer.pk, self.wholesaler.pk]).update(
            conflict_set=self.conflict, updated_at=timezone.now())
        self.url = reverse("admin:evidence_conflictset_decide", args=[self.conflict.pk])
        self.client.force_login(self.admin)

    def test_the_list_links_open_conflicts_to_the_form(self) -> None:
        response = self.client.get(reverse("admin:evidence_conflictset_changelist"))
        self.assertContains(response, self.url)

    def test_an_admin_resolves_with_a_note(self) -> None:
        response = self.client.post(self.url, {"claim": self.wholesaler.pk, "note": "Checked the filing."})
        self.assertEqual(response.status_code, 302)
        self.conflict.refresh_from_db()
        self.assertEqual((self.conflict.status, self.conflict.selected_claim, self.conflict.resolved_by),
                         ("RESOLVED", self.wholesaler, self.admin))
        self.assertEqual(ProfileField.objects.get(company=self.company, field_definition=self.status_field).value, "Wholesaler")

    def test_an_admin_can_accept_a_conflict_as_unresolved(self) -> None:
        self.client.post(self.url, {"accept_as_unresolved": "on", "note": "Both stay for now."})
        self.conflict.refresh_from_db()
        self.assertEqual((self.conflict.status, self.conflict.selected_claim), ("ACCEPTED_AS_UNRESOLVED", None))

    def test_a_note_and_exactly_one_decision_are_required(self) -> None:
        for data in ({"claim": self.retailer.pk, "note": ""}, {"note": "n"},
                     {"claim": self.retailer.pk, "accept_as_unresolved": "on", "note": "n"}):
            with self.subTest(data=data):
                self.assertEqual(self.client.post(self.url, data).status_code, 200)
        self.conflict.refresh_from_db()
        self.assertEqual(self.conflict.status, "OPEN")

    def test_a_claim_from_another_conflict_cannot_be_chosen(self) -> None:
        stranger = make_claim(self.company, self.model_field, "Retailer")
        self.assertEqual(self.client.post(self.url, {"claim": stranger.pk, "note": "n"}).status_code, 200)
        self.conflict.refresh_from_db()
        self.assertEqual(self.conflict.status, "OPEN")

    def test_a_decided_conflict_cannot_be_decided_again_in_the_form(self) -> None:
        self.client.post(self.url, {"claim": self.retailer.pk, "note": "first"})
        self.assertEqual(self.client.post(self.url, {"claim": self.wholesaler.pk, "note": "second"}).status_code, 302)
        self.conflict.refresh_from_db()
        self.assertEqual((self.conflict.selected_claim, self.conflict.resolution_note), (self.retailer, "first"))

    def test_people_who_are_not_admins_cannot_open_the_form(self) -> None:
        for person in (self.sales, self.manager):  # the admin site itself is for ADMIN users only
            with self.subTest(person=person.email):
                self.client.force_login(person)
                self.assertEqual(self.client.get(self.url).status_code, 302)
                self.client.post(self.url, {"claim": self.retailer.pk, "note": "n"})
        self.conflict.refresh_from_db()
        self.assertEqual(self.conflict.status, "OPEN")

    def test_an_unknown_conflict_is_not_found(self) -> None:
        self.assertEqual(self.client.get(reverse("admin:evidence_conflictset_decide", args=[99999])).status_code, 404)
