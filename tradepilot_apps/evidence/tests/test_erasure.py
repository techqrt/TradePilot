import json
import logging
from io import StringIO

from django.apps import apps
from django.core.management import CommandError, call_command

from tradepilot_apps.common.exceptions import BusinessRuleError, ForbiddenError
from tradepilot_apps.common.models import ProviderCode, SourceType
from tradepilot_apps.companies.models import Company, CompanyProviderRecord, Contact
from tradepilot_apps.evidence.models import ConflictSet, ErasedPerson, EvidenceClaim, ProfileField, Source
from tradepilot_apps.evidence.services import erasure
from tradepilot_apps.evidence.services.evidence_intake import EvidenceIntake
from tradepilot_apps.evidence.tests.factories import make_definition
from tradepilot_apps.notes_actions.models import Action, ActionSuggestion, Note
from tradepilot_apps.research.agents.common import ClaimWriter
from tradepilot_apps.research.agents.people import PeopleHandler, Person
from tradepilot_apps.research.models import ResearchGap
from tradepilot_apps.research.tests.helpers import ResearchTestCase

NAME, EMAIL = "Dana Smith", "dana.smith@acme.example"


class ErasureTestCase(ResearchTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.buyer = make_definition("people.buying_sourcing_decision_maker", owner_type="RESEARCH")
        self.staff = make_definition("people.public_staff_contacts", owner_type="RESEARCH", cardinality="MANY")
        self.link = make_definition("people.executive_linkedin", owner_type="RESEARCH", data_type="URL")

    def claim(self, definition, value, quote="", company=None):
        source = Source.objects.create(source_type=SourceType.OFFICIAL_COMPANY, url="https://acme.example/team", title="Team", provider=ProviderCode.WEBSITE_FETCH)
        return EvidenceIntake.add_claim(company=company or self.company, definition=definition, value=value,
                                        source_type=SourceType.OFFICIAL_COMPANY, source=source, supporting_evidence=quote)

    def everywhere(self) -> str:
        rows = []
        for model in apps.get_models():
            if model.__module__.startswith("tradepilot_apps."):
                rows.append(json.dumps(list(model.objects.values()), default=str, ensure_ascii=False))
        return " ".join(rows).casefold()

    def plant(self):
        self.claim(self.buyer, NAME, f"Buyer: {NAME}")
        self.claim(self.staff, f"{NAME}, Buyer, {EMAIL}, +1 555 010 2030", "listed")
        self.claim(self.staff, "Lee Wong, Sales, lee@acme.example", "listed")
        self.claim(self.link, "https://linkedin.com/in/dana-smith", "profile")
        contact = Contact.create(self.company.pk, NAME, self.user.pk, email=EMAIL, phone="+1 555 010 2030", job_title="Buyer")
        Note.create(self.company.pk, f"Called {NAME} at {EMAIL}.", self.user.pk, contact_id=contact.pk)
        Action.create(self.company.pk, "Call dana   SMITH", "FOLLOW_UP", self.user.pk)
        ActionSuggestion.objects.create(company=self.company, suggestion_type="NEXT_ACTION", title=f"Approach {NAME}", rationale="r",
                                        generated_by="g", dedupe_key="k")
        ResearchGap.objects.create(company=self.company, description=f"Confirm {NAME}'s role", reason="UNKNOWN")
        CompanyProviderRecord.objects.create(company=self.company, provider_code="APOLLO", dataset="organization", payload={"x": [{"who": NAME}]})
        return contact

    def erase(self):
        return erasure.erase(erasure.build_target(NAME), self.user)


class EraseTests(ErasureTestCase):
    def test_nothing_of_the_person_is_left_and_others_stay(self) -> None:
        contact = self.plant()
        record = self.erase()
        text = self.everywhere()
        for trace in ("dana smith", "dana.smith", "dana   smith", "dana-smith", "555 010 2030"):
            self.assertNotIn(trace, text, trace)
        self.assertEqual(record.claims_removed, 3)
        self.assertIn("lee wong", text)
        contact.refresh_from_db()
        self.assertEqual((contact.full_name, contact.email, contact.phone, contact.is_active, contact.do_not_contact),
                         ("Erased person", None, None, False, True))
        self.assertFalse(ProfileField.objects.filter(field_definition=self.buyer).exists())
        self.assertEqual(ProfileField.objects.get(field_definition=self.staff).value, ["Lee Wong, Sales, lee@acme.example"])

    def test_an_address_known_only_from_a_staff_list_is_found_too(self) -> None:
        email = make_definition("people.decision_maker_public_email", owner_type="RESEARCH", data_type="EMAIL")
        address = "ds77@acme.example"  # nothing in it spells the name
        self.claim(self.staff, f"{NAME}, Buyer, {address}", "listed")
        self.claim(email, address, "write to us here")  # no name anywhere in this claim
        self.assertEqual(self.erase().claims_removed, 2)
        self.assertNotIn("ds77", self.everywhere())

    def test_every_company_is_covered(self) -> None:
        other = Company.create("Other", self.user.pk)
        self.claim(self.buyer, NAME, NAME)
        self.claim(self.buyer, NAME, NAME, company=other)
        self.assertEqual(self.erase().claims_removed, 2)

    def test_a_decided_conflict_keeps_no_trace_and_does_not_break(self) -> None:
        make = lambda value, url: EvidenceIntake.add_claim(
            company=self.company, definition=self.buyer, value=value, source_type=SourceType.NEWS_PRESS,
            source=Source.objects.create(source_type=SourceType.NEWS_PRESS, url=url, title="t"), supporting_evidence=value)
        chosen = make(NAME, "https://a.example")
        make("Lee Wong", "https://b.example")
        conflict = ConflictSet.objects.get()
        ConflictSet.resolve(conflict.pk, chosen.pk, self.user, f"{NAME} confirmed by phone")
        self.erase()
        conflict.refresh_from_db()
        self.assertEqual((conflict.status, conflict.selected_claim_id), ("ACCEPTED_AS_UNRESOLVED", None))
        self.assertNotIn("dana", conflict.resolution_note.casefold())

    def test_an_older_claim_that_was_replaced_does_not_come_back_wrongly(self) -> None:
        source = Source.objects.create(source_type=SourceType.OFFICIAL_COMPANY, url="https://acme.example", title="t", provider=ProviderCode.WEBSITE_FETCH)
        def add(value):
            return EvidenceIntake.add_claim(company=self.company, definition=self.buyer, value=value, source_type=SourceType.OFFICIAL_COMPANY,
                                            source=source, supporting_evidence=value)
        old = add("Lee Wong")
        add(NAME)
        newest = add("Kim Park")
        self.erase()
        old.refresh_from_db()
        self.assertEqual(old.superseded_by_id, newest.pk)

    def test_only_an_admin_and_only_a_full_name(self) -> None:
        self.plant()
        with self.assertRaises(ForbiddenError):
            erasure.erase(erasure.build_target(NAME), self.other_user)
        for name in ("Dana", "  ", "D."):
            with self.assertRaises(BusinessRuleError):
                erasure.build_target(name)
        self.assertIn("dana smith", self.everywhere())

    def test_only_hashes_are_kept_and_nothing_names_the_person_in_the_logs(self) -> None:
        self.plant()
        with self.assertLogs(level=logging.DEBUG) as logs:
            logging.getLogger("x").debug("start")
            self.erase()
        self.assertNotIn("dana", " ".join(logs.output).casefold())
        self.assertTrue(ErasedPerson.objects.exists())
        self.assertNotIn("dana", json.dumps(list(ErasedPerson.objects.values()), default=str).casefold())

    def test_research_does_not_collect_them_again(self) -> None:
        self.plant()
        self.erase()
        writer = ClaimWriter(self.company, None, "x")
        source = Source.objects.create(source_type=SourceType.OFFICIAL_COMPANY, url="https://acme.example/2", title="t")
        for definition, value in ((self.buyer, "DANA SMITH"), (self.staff, f"D. S., Buyer, {EMAIL}")):
            self.assertIsNone(writer.claim_from_registry(definition, definition.field_key, value, source, SourceType.OFFICIAL_COMPANY, "q"))
        self.assertIsNotNone(writer.claim_from_registry(self.buyer, self.buyer.field_key, "Kim Park", source, SourceType.OFFICIAL_COMPANY, "q"))
        people = [Person(NAME, "Buyer", None, "q"), Person("Kim Park", "Buyer", None, "q")]
        kept, held = PeopleHandler._without_do_not_contact(self.company, people)
        self.assertEqual(([p.name for p in kept], held), (["Kim Park"], 1))


class CommandTests(ErasureTestCase):
    def call(self, *args) -> str:
        out = StringIO()
        call_command("erase_person", "--name", NAME, *args, stdout=out)
        return out.getvalue()

    def test_without_confirm_it_only_counts(self) -> None:
        self.plant()
        before = self.everywhere()
        text = self.call()
        self.assertIn("Claims: 3", text)
        self.assertIn("Nothing was changed", text)
        self.assertEqual(self.everywhere(), before)
        self.assertNotIn("Dana", text)

    def test_confirm_needs_an_admin(self) -> None:
        self.plant()
        for who in ("", "other@example.com", "nobody@example.com"):
            with self.assertRaises(CommandError):
                self.call("--confirm", "--by", who)
        self.assertIn("Erased", self.call("--confirm", "--by", "admin@example.com"))
        self.assertNotIn("dana smith", self.everywhere())
