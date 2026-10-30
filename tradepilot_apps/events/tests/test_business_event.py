from datetime import date

from django.core.exceptions import ValidationError
from django.urls import reverse

from tradepilot_apps.common.exceptions import BusinessRuleError
from tradepilot_apps.events.models import BusinessEvent, EventType
from tradepilot_apps.evidence.tests.base import EvidenceTestCase
from tradepilot_apps.evidence.tests.factories import link, make_claim, make_verified_claim


class BusinessEventTests(EvidenceTestCase):
    def make(self, **fields) -> BusinessEvent:
        return BusinessEvent.objects.create(**{
            "company": self.company, "event_type": "NEW_STORES", "title": "Opens 12 stores", **fields})

    def test_defaults_do_not_look_like_facts(self) -> None:
        event = self.make()
        self.assertEqual((event.verification_status, event.is_buying_trigger, event.description), ("UNVERIFIED", False, ""))
        self.assertIsNone(event.event_date)
        self.assertIsNone(event.confidence)
        self.assertIsNotNone(event.updated_at)

    def test_the_eleven_event_types(self) -> None:
        self.assertEqual(len(EventType.values), 11)
        self.assertIn("SOURCING_CHANGE", EventType.values)

    def test_the_type_is_restricted_to_the_enum(self) -> None:
        with self.assertRaises(ValidationError):
            BusinessEvent(company=self.company, event_type="PARTY", title="x").full_clean()

    def test_a_title_is_trimmed(self) -> None:
        self.assertEqual(self.make(title="  Funding round  ").title, "Funding round")

    def test_verified_needs_a_verified_claim(self) -> None:
        with self.assertRaises(BusinessRuleError):
            self.make(verification_status="VERIFIED")
        event = self.make()
        link(event, make_claim(self.company, self.status_field, "x"))
        event.verification_status = "VERIFIED"
        with self.assertRaises(BusinessRuleError):
            event.save()
        link(event, make_verified_claim(self.company))
        event.save()
        self.assertEqual(event.verification_status, "VERIFIED")

    def test_events_list_newest_first_per_company(self) -> None:
        old = self.make(event_date=date(2025, 1, 1))
        new = self.make(event_date=date(2026, 1, 1), title="Later")
        self.assertEqual(list(self.company.business_events.all())[:2], [new, old])

    def test_the_admin_lists_events_and_never_deletes_them(self) -> None:
        event = self.make()
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(reverse("admin:events_businessevent_changelist")).status_code, 200)
        self.assertEqual(self.client.get(reverse("admin:events_businessevent_delete", args=[event.pk])).status_code, 403)
