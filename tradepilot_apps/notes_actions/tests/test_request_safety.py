"""The bugs and safety rules the frontend reported on 2026-12-03, each as the request that showed it."""

from urllib.parse import urlencode

from django.urls import reverse

from tradepilot.config import Configurations
from tradepilot_apps.companies.models import Company, Contact
from tradepilot_apps.evidence.tests.api_base import EvidenceApiTestCase
from tradepilot_apps.evidence.tests.factories import make_definition, make_source
from tradepilot_apps.notes_actions.models import Action, ActionSuggestion, Note
from tradepilot_apps.notes_actions.services.suggestion_intake import SuggestionIntake
from tradepilot_apps.research.models import ResearchRun
from tradepilot_apps.research.services.suggestion_source import ResearchSuggestionSource
from tradepilot_apps.evidence.models import ConflictSet

DUE = "2027-01-01T10:00:00Z"


class SafetyTestCase(EvidenceApiTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.sign_in_as("admin@example.com")

    def action(self, **fields):
        payload = {"company_id": self.company.pk, "action_type": "CALL", "title": "t", **fields}
        return self.post("notes-action-create", payload)

    def scheduled(self, **fields):
        return self.action(status="OPEN", assigned_to_id=self.admin.pk, due_at=DUE, **fields)

    def contact(self, **fields) -> Contact:
        return Contact.create(self.company.pk, "Pat Example", self.admin.pk, **fields)


class BadValueTests(SafetyTestCase):
    def test_a_filter_value_the_column_cannot_hold_is_a_400_on_every_list(self) -> None:
        lists = {"companies-contact-get-all": "doNotContact", "notes-action-get-all": "companyId", "research-run-get-all": "companyId",
                 "evidence-claim-get-all": "companyId", "evidence-conflict-get-all": "companyId", "research-gap-get-all": "companyId",
                 "notes-suggestion-get-all": "companyId", "scoring-score-get-all": "companyId"}
        for name, key in lists.items():
            for value in ("abc", "", "9" * 30):
                with self.subTest(list=name, value=value):
                    response = self.get(name, filter_key=key, filter_value=value)
                    self.assertEqual(response.status_code, 400, response.content)

    def test_good_filter_values_still_filter(self) -> None:
        self.contact(do_not_contact=True)
        for value, count in (("true", 1), ("TRUE", 1), ("false", 0)):
            self.assertEqual(self.get("companies-contact-get-all", filter_key="doNotContact", filter_value=value).json()["data"]["totalCount"], count)
        self.assertEqual(self.get("companies-contact-get-all", filter_key="companyId", filter_value=str(self.company.pk)).json()["data"]["totalCount"], 1)

    def test_an_empty_company_id_is_refused_instead_of_listing_every_company(self) -> None:
        for name in ("companies-contact-get-all", "evidence-claim-get-all", "evidence-conflict-get-all", "research-gap-get-all",
                     "notes-suggestion-get-all", "notes-action-get-all", "notes-note-get-all", "research-run-get-all", "scoring-score-get-all"):
            with self.subTest(list=name):
                response = self.get(name, company_id="")
                self.assertEqual(response.status_code, 400, response.content)
                self.assertIn("company_id", self.errors(response))

    def test_an_in_progress_follow_up_can_lose_its_due_time(self) -> None:
        action = self.scheduled().json()["data"]["actionId"]
        self.put("notes-action-update-status", {"action_id": action, "status": "IN_PROGRESS"})
        response = self.put("notes-action-update", {"action_id": action, "due_at": None})
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual((response.json()["data"]["dueAt"], response.json()["data"]["isOverdue"]), (None, False))

    def test_numbers_are_not_names_and_yes_is_not_true(self) -> None:
        cases = (("companies-company-create", {"display_name": 123}),
                 ("companies-contact-create", {"company_id": self.company.pk, "full_name": 123}),
                 ("companies-contact-create", {"company_id": self.company.pk, "full_name": "A B", "do_not_contact": "yes"}),
                 ("companies-contact-create", {"company_id": self.company.pk, "full_name": "A B", "do_not_contact": 1}),
                 ("notes-action-create", {"company_id": self.company.pk, "action_type": "CALL", "title": 77}))
        for name, payload in cases:
            with self.subTest(payload=payload):
                self.assertEqual(self.post(name, payload).status_code, 400)
        ok = self.post("companies-contact-create", {"company_id": self.company.pk, "full_name": "A B", "do_not_contact": "true"})
        self.assertTrue(ok.json()["data"]["doNotContact"])

    def test_a_time_needs_a_zone(self) -> None:
        self.assertEqual(self.action(due_at="2027-01-01T10:00:00").status_code, 400)
        self.assertEqual(self.action(status="DONE", outcome="NOT_APPLICABLE", completed_at="2026-01-01T10:00:00").status_code, 400)
        response = self.action(due_at="2027-01-01T10:00:00+05:30")
        self.assertEqual(response.json()["data"]["dueAt"], "2027-01-01T04:30:00Z")
        draft = response.json()["data"]["actionId"]
        self.assertEqual(self.put("notes-action-update-status", {"action_id": draft, "status": "OPEN", "assigned_to_id": self.admin.pk,
                                                                  "due_at": "2027-01-01T10:00:00"}).status_code, 400)


class AddressAndBodyTests(SafetyTestCase):
    def test_a_write_ignores_the_address(self) -> None:
        url = f"{reverse('notes-note-create')}?{urlencode({'company_id': self.company.pk, 'content': 'in the address'})}"
        self.assertEqual(self.client.post(url, {}, format="json").status_code, 400)
        self.assertFalse(Note.objects.exists())
        response = self.client.post(f"{reverse('notes-note-create')}?content=address", {"company_id": self.company.pk, "content": "body"}, format="json")
        self.assertEqual(response.json()["data"]["content"], "body")

    def test_a_delete_ignores_the_body(self) -> None:
        note = Note.create(self.company.pk, "x", self.admin.pk)
        self.assertEqual(self.client.delete(reverse("notes-note-delete"), {"note_id": note.pk}, format="json").status_code, 400)
        self.assertEqual(self.delete("notes-note-delete", note_id=note.pk).status_code, 200)


class DoNotContactTests(SafetyTestCase):
    def test_nothing_new_is_planned_for_the_person_but_the_past_can_be_recorded(self) -> None:
        blocked = self.contact(do_not_contact=True)
        for response in (self.action(contact_id=blocked.pk), self.scheduled(contact_id=blocked.pk)):
            self.assertEqual(response.status_code, 409, response.content)
            self.assertIn("do not contact", response.json()["message"])
        logged = self.action(contact_id=blocked.pk, status="DONE", outcome="NOT_APPLICABLE")
        self.assertEqual(logged.status_code, 201, logged.content)
        self.assertEqual(self.put("notes-action-update-status", {"action_id": logged.json()["data"]["actionId"], "status": "OPEN",
                                                                  "outcome_note": "again", "due_at": DUE}).status_code, 409)

    def test_an_existing_follow_up_cannot_be_moved_to_them_or_rescheduled_but_can_be_closed(self) -> None:
        pat = self.contact()
        planned = self.scheduled(contact_id=pat.pk).json()["data"]["actionId"]
        other = self.scheduled().json()["data"]["actionId"]
        Contact.objects.filter(pk=pat.pk).update(do_not_contact=True)
        self.assertEqual(self.put("notes-action-update", {"action_id": other, "contact_id": pat.pk}).status_code, 409)
        self.assertEqual(self.put("notes-action-update", {"action_id": planned, "due_at": "2027-02-01T10:00:00Z"}).status_code, 409)
        self.assertEqual(self.put("notes-action-update", {"action_id": planned, "title": "renamed"}).status_code, 200)
        self.assertEqual(self.put("notes-action-update-status", {"action_id": planned, "status": "IN_PROGRESS"}).status_code, 409)
        self.assertEqual(self.put("notes-action-update-status", {"action_id": planned, "status": "CANCELLED"}).status_code, 200)

    def test_accepting_a_suggestion_about_them_is_refused(self) -> None:
        blocked = self.contact(do_not_contact=True)
        suggestion = ActionSuggestion.objects.create(company=self.company, contact=blocked, suggestion_type="NEXT_ACTION", title="t",
                                                     rationale="r", generated_by="g", dedupe_key="k")
        self.assertEqual(self.put("notes-suggestion-accept", {"suggestion_id": suggestion.pk}).status_code, 409)
        suggestion.refresh_from_db()
        self.assertEqual((suggestion.state, Action.objects.count()), ("SUGGESTED", 0))

    def test_a_contact_with_live_follow_ups_cannot_be_deleted(self) -> None:
        pat = self.contact()
        action = self.scheduled(contact_id=pat.pk).json()["data"]["actionId"]
        response = self.delete("companies-contact-delete", contact_id=pat.pk)
        self.assertEqual(response.status_code, 409, response.content)
        self.put("notes-action-update-status", {"action_id": action, "status": "CANCELLED"})
        self.assertEqual(self.delete("companies-contact-delete", contact_id=pat.pk).status_code, 200)

    def test_adding_the_address_again_keeps_the_flag(self) -> None:
        pat = self.contact(email="Pat@Example.com", do_not_contact=True)
        self.delete("companies-contact-delete", contact_id=pat.pk)
        again = self.post("companies-contact-create", {"company_id": self.company.pk, "full_name": "Pat Again", "email": "pat@example.com",
                                                        "do_not_contact": False})
        self.assertTrue(again.json()["data"]["doNotContact"])
        other = Contact.create(self.company.pk, "Someone Else", self.admin.pk, email="else@example.com")
        self.assertFalse(other.do_not_contact)
        changed = Contact.create(self.company.pk, "Third Person", self.admin.pk)
        response = self.put("companies-contact-update", {"contact_id": changed.pk, "email": "pat@example.com"})
        self.assertEqual(response.status_code, 409, response.content)  # the address is in use by 'Pat Again'
        self.delete("companies-contact-delete", contact_id=again.json()["data"]["contactId"])
        response = self.put("companies-contact-update", {"contact_id": changed.pk, "email": "pat@example.com"})
        self.assertTrue(response.json()["data"]["doNotContact"])

    def test_another_companys_deleted_contact_changes_nothing(self) -> None:
        pat = self.contact(email="pat@example.com", do_not_contact=True)
        Contact.remove(pat.pk)
        other = Company.create("Elsewhere", self.admin.pk)
        self.assertFalse(Contact.create(other.pk, "Pat There", self.admin.pk, email="pat@example.com").do_not_contact)


class CompanyRestoreTests(SafetyTestCase):
    def test_delete_says_what_it_hides_and_restore_brings_it_back(self) -> None:
        self.contact()
        Contact.create(self.company.pk, "No Calls", self.admin.pk, do_not_contact=True)
        self.scheduled()
        hidden = self.delete("companies-company-delete", company_id=self.company.pk).json()["data"]
        self.assertEqual(hidden, {"hiddenContacts": 2, "hiddenDoNotContact": 1, "hiddenFollowUps": 1})
        response = self.put("companies-company-restore", {"company_id": self.company.pk})
        self.assertEqual((response.status_code, response.json()["data"]["companyId"]), (200, self.company.pk))
        self.assertEqual(self.get("companies-contact-get-all", company_id=self.company.pk).json()["data"]["totalCount"], 2)
        self.assertEqual(self.get("notes-action-get-all", company_id=self.company.pk).json()["data"]["totalCount"], 1)

    def test_only_a_deleted_unmerged_company_by_a_manager_or_admin(self) -> None:
        self.assertEqual(self.put("companies-company-restore", {"company_id": self.company.pk}).status_code, 409)
        self.assertEqual(self.put("companies-company-restore", {"company_id": 999999}).status_code, 404)
        other = Company.create("Merged", self.admin.pk)
        Company.objects.filter(pk=other.pk).update(is_active=False, merged_into=self.company)
        self.assertEqual(self.put("companies-company-restore", {"company_id": other.pk}).status_code, 409)
        Company.remove(self.company.pk)
        self.sign_in()
        self.assertEqual(self.put("companies-company-restore", {"company_id": self.company.pk}).status_code, 403)


class RunListAndConflictTests(SafetyTestCase):
    def test_the_run_list_applies_search_and_dates(self) -> None:
        ResearchRun.objects.create(company=self.company, objective="o", max_source_queries=5, requested_by=self.admin)
        count = lambda **query: self.get("research-run-get-all", **query).json()["data"]["totalCount"]
        self.assertEqual((count(search_key="example"), count(search_key="zzz")), (1, 0))
        self.assertEqual((count(from_date="01-01-20"), count(from_date="01-01-60"), count(to_date="01-01-20")), (1, 0, 0))

    def test_deciding_a_conflict_closes_its_suggestion_only(self) -> None:
        field = make_definition("company.business_type", owner_type="RESEARCH")
        for number, value in enumerate(("Brand", "Retailer")):
            self.research(field, value, source=make_source(url=f"https://x.example/{number}"))
        SuggestionIntake.run(ResearchSuggestionSource(), self.company.pk)
        other = ActionSuggestion.objects.create(company=self.company, suggestion_type="NEXT_ACTION", title="t", rationale="r",
                                                generated_by="g", dedupe_key="other")
        conflict = ConflictSet.objects.get()
        ConflictSet.resolve(conflict.pk, conflict.claims.first().pk, self.admin, "checked")
        closed = ActionSuggestion.objects.get(dedupe_key=f"rules:conflict:{conflict.pk}")
        other.refresh_from_db()
        self.assertEqual((closed.state, closed.decided_by_id, closed.decision_reason, other.state),
                         ("DISMISSED", self.admin.pk, "The conflict was decided", "SUGGESTED"))


class ProxySettingTests(SafetyTestCase):
    def test_the_number_of_proxies_comes_from_the_environment(self) -> None:
        read = {"SECRET_KEY": "x" * 40}
        self.assertEqual(Configurations.from_reader(read.get).num_proxies, 0)
        self.assertEqual(Configurations.from_reader({**read, "NUM_PROXIES": "1"}.get).num_proxies, 1)

    def test_the_throttles_use_that_setting(self) -> None:
        from django.conf import settings

        from tradepilot.config import configurations

        self.assertEqual(settings.REST_FRAMEWORK["NUM_PROXIES"], configurations.num_proxies)
