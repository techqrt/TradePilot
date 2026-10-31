from datetime import timedelta

from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from tradepilot_apps.activity_log.models import ActivityLog
from tradepilot_apps.common.models import SourceType, VerificationStatus
from tradepilot_apps.companies.models import Company, Contact
from tradepilot_apps.evidence.models import EvidenceClaim
from tradepilot_apps.evidence.tests.api_base import EvidenceApiTestCase
from tradepilot_apps.evidence.tests.factories import make_source
from tradepilot_apps.notes_actions.models import Action, Note

NOTE_LOGGER = "tradepilot_apps.notes_actions.views.note"
SECRET_BODY = "Priya Privatename wants 500 units, call her on +44 7700 900123"
ENDPOINTS = [("post", "notes-note-create"), ("put", "notes-note-update"), ("delete", "notes-note-delete"),
             ("get", "notes-note-get"), ("get", "notes-note-get-all")]


class NoteApiTestCase(EvidenceApiTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        cls.other_company = Company.create("Other Co", cls.admin.pk)
        cls.contact = Contact.create(cls.company.pk, "Pat Example", cls.admin.pk)
        cls.other_contact = Contact.create(cls.other_company.pk, "Sam Example", cls.admin.pk)

    def write(self, content: str = "Asked for a catalogue", **fields):
        return self.post("notes-note-create", {"company_id": self.company.pk, "content": content, **fields})

    def edit(self, note_id: int, **fields):
        return self.put("notes-note-update", {"note_id": note_id, **fields})

    def note(self, content: str = "Asked for a catalogue", author=None, company=None, **related) -> Note:
        return Note.create((company or self.company).pk, content, (author or self.user).pk, **related)

    def names(self, response) -> list[str]:
        return [row["content"] for row in response.json()["data"]["data"]]

    def verified_claim(self, company=None) -> EvidenceClaim:
        return self.research(self.status_field, "Active", source_type=SourceType.GOVERNMENT_REGISTRY,
                             status=VerificationStatus.VERIFIED, company=company)


class NoteAccessTests(NoteApiTestCase):
    def test_every_endpoint_needs_a_signed_in_user(self) -> None:
        self.sign_out()
        for method, name in ENDPOINTS:
            with self.subTest(endpoint=name):
                self.assertEqual(getattr(self.client, method)(reverse(name)).status_code, 401)


class CreateNoteApiTests(NoteApiTestCase):
    def test_a_note_is_user_provided_and_written_by_the_signed_in_user(self) -> None:
        with self.assertLogs(NOTE_LOGGER, level="INFO"):
            response = self.write(note_type="CALL")
        self.assertEqual(response.status_code, 201, response.content)
        body = response.json()
        self.assertEqual((body["status"], body["message"]), (True, "Note created"))
        data = body["data"]
        self.assertEqual((data["companyId"], data["companyName"], data["noteType"], data["content"]), (self.company.pk, "Example Co", "CALL", "Asked for a catalogue"))
        self.assertEqual((data["verificationStatus"], data["createdById"], data["createdByName"]), ("USER_PROVIDED", self.user.pk, "Example Sales"))
        self.assertEqual((data["replyCount"], data["evidenceClaimCount"], data["evidenceClaimIds"]), (0, 0, []))
        for unset in ("contactId", "contactName", "actionId", "aboutClaimId", "parentNoteId"):
            self.assertIsNone(data[unset], unset)

    def test_the_author_is_always_the_signed_in_user(self) -> None:
        for number in range(6):  # push contact ids above every user id so an id mix-up cannot hide
            last = Contact.create(self.company.pk, f"Spare {number}", self.admin.pk)
        action = Action.create(self.company.pk, "Send catalogue", "SEND_CATALOGUE", self.user.pk)
        data = self.write(contact_id=last.pk, action_id=action.pk, created_by_id=self.manager.pk, created_by=self.admin.pk).json()["data"]
        self.assertEqual((data["createdById"], data["createdByName"]), (self.user.pk, "Example Sales"))
        self.assertEqual(Note.objects.get(pk=data["noteId"]).created_by_id, self.user.pk)

    def test_the_type_defaults_to_general_and_the_body_is_trimmed(self) -> None:
        data = self.write("   spaced out  ").json()["data"]
        self.assertEqual((data["noteType"], data["content"]), ("GENERAL", "spaced out"))

    def test_it_can_be_tied_to_a_contact_an_action_and_a_claim(self) -> None:
        action = Action.create(self.company.pk, "Send catalogue", "SEND_CATALOGUE", self.user.pk)
        claim = self.research(self.status_field, "Active")
        data = self.write(contact_id=self.contact.pk, action_id=action.pk, about_claim_id=claim.pk).json()["data"]
        self.assertEqual((data["contactId"], data["contactName"], data["actionId"], data["aboutClaimId"]),
                         (self.contact.pk, "Pat Example", action.pk, claim.pk))

    def test_bad_input_is_a_400_that_names_the_field(self) -> None:
        cases = [({"content": None}, "content"), ({"content": "   "}, "content"), ({"content": "x" * 5001}, "content"),
                 ({"note_type": "RANT"}, "note_type"), ({"verification_status": "INFERRED"}, "verification_status"),
                 ({"verification_status": "UNVERIFIED"}, "verification_status"), ({"contact_id": 0}, "contact_id"),
                 ({"evidence_claim_ids": "1"}, "evidence_claim_ids"), ({"evidence_claim_ids": [0]}, "evidence_claim_ids"),
                 ({"evidence_claim_ids": list(range(1, 52))}, "evidence_claim_ids"), ({"company_id": 0}, "company_id")]
        for fields, field in cases:
            with self.subTest(fields=list(fields)):
                response = self.write(**fields)
                self.assertEqual(response.status_code, 400, response.content)
                self.assertIn(field, self.errors(response))
        self.assertFalse(Note.objects.exists())

    def test_the_company_must_exist_and_be_active(self) -> None:
        gone = Company.create("Gone", self.admin.pk)
        Company.remove(gone.pk)
        for company_id in (999999, gone.pk):
            with self.subTest(company_id=company_id):
                self.assertEqual(self.post("notes-note-create", {"company_id": company_id, "content": "x"}).status_code, 404)

    def test_what_a_note_points_at_must_exist(self) -> None:
        for field in ("contact_id", "action_id", "parent_note_id", "about_claim_id"):
            with self.subTest(field=field):
                response = self.write(**{field: 999999})
                self.assertEqual(response.status_code, 400, response.content)
                self.assertIn(field, self.errors(response))
        self.assertFalse(Note.objects.exists())

    def test_a_contact_action_or_claim_of_another_company_is_refused(self) -> None:
        other_action = Action.create(self.other_company.pk, "x", "CALL", self.admin.pk)
        other_claim = self.research(self.status_field, "Elsewhere", company=self.other_company)
        for fields in ({"contact_id": self.other_contact.pk}, {"action_id": other_action.pk}, {"about_claim_id": other_claim.pk},
                       {"evidence_claim_ids": [other_claim.pk]}):
            with self.subTest(fields=fields):
                self.assertEqual(self.write(**fields).status_code, 409)
        self.assertFalse(Note.objects.exists())

    def test_a_deactivated_contact_cannot_be_attached(self) -> None:
        Contact.remove(self.contact.pk)
        self.assertEqual(self.write(contact_id=self.contact.pk).status_code, 400)

    def test_the_body_never_reaches_the_log_or_the_activity_log(self) -> None:
        with self.assertLogs(NOTE_LOGGER, level="INFO") as logs:
            self.write(SECRET_BODY)
        text = " ".join(logs.output)
        self.assertIn("note_id=", text)
        for private in (SECRET_BODY, "Priya", "+44 7700"):
            self.assertNotIn(private, text)
        for entry in ActivityLog.objects.filter(model="Note"):
            self.assertNotIn("Priya", str(entry.details))
        self.assertEqual(ActivityLog.objects.get(model="Note", action="Create").user_id, self.user.pk)

    def test_writing_a_note_never_creates_or_changes_a_claim(self) -> None:
        claim = self.verified_claim()
        before = (EvidenceClaim.objects.count(), EvidenceClaim.objects.get(pk=claim.pk).updated_at)
        self.write(about_claim_id=claim.pk, evidence_claim_ids=[claim.pk], verification_status="VERIFIED")
        self.write("A second note", verification_status="CONFLICTING", about_claim_id=claim.pk)
        self.assertEqual((EvidenceClaim.objects.count(), EvidenceClaim.objects.get(pk=claim.pk).updated_at), before)


class StatusAndClaimLinkTests(NoteApiTestCase):
    def test_verified_is_refused_without_a_verified_claim(self) -> None:
        self.assertEqual(self.write(verification_status="VERIFIED").status_code, 409)
        unverified = self.research(self.status_field, "Active")
        response = self.write(verification_status="VERIFIED", evidence_claim_ids=[unverified.pk])
        self.assertEqual(response.status_code, 409, response.content)
        self.assertIn("VERIFIED needs", response.json()["message"])
        self.assertFalse(Note.objects.exists())  # nothing half-written

    def test_verified_is_allowed_with_a_linked_verified_claim(self) -> None:
        claim = self.verified_claim()
        response = self.write(verification_status="VERIFIED", evidence_claim_ids=[claim.pk])
        self.assertEqual(response.status_code, 201, response.content)
        data = response.json()["data"]
        self.assertEqual((data["verificationStatus"], data["evidenceClaimIds"], data["evidenceClaimCount"]), ("VERIFIED", [claim.pk], 1))

    def test_a_note_is_never_verified_by_itself(self) -> None:
        claim = self.verified_claim()
        data = self.write(evidence_claim_ids=[claim.pk]).json()["data"]
        self.assertEqual(data["verificationStatus"], "USER_PROVIDED")  # linking does not promote it

    def test_a_note_that_contradicts_a_claim_can_be_marked_conflicting(self) -> None:
        claim = self.research(self.status_field, "Active")
        data = self.write("They say the company closed last year", verification_status="CONFLICTING", about_claim_id=claim.pk).json()["data"]
        self.assertEqual((data["verificationStatus"], data["aboutClaimId"]), ("CONFLICTING", claim.pk))
        self.assertEqual(EvidenceClaim.objects.get(pk=claim.pk).verification_status, "UNVERIFIED")  # the claim is not touched

    def test_duplicate_claim_ids_link_once(self) -> None:
        claim = self.research(self.status_field, "Active")
        self.assertEqual(self.write(evidence_claim_ids=[claim.pk, claim.pk]).json()["data"]["evidenceClaimIds"], [claim.pk])

    def test_claims_the_author_cannot_see_cannot_be_linked(self) -> None:
        hidden = self.research(self.model_field, "Secret", source=self.restricted_source())
        for fields in ({"evidence_claim_ids": [hidden.pk]}, {"about_claim_id": hidden.pk}):
            with self.subTest(fields=fields):
                response = self.write(**fields)
                self.assertEqual(response.status_code, 400, response.content)
        self.sign_in_as("manager@example.com")
        self.assertEqual(self.write(about_claim_id=hidden.pk).status_code, 400)  # not even for a manager: notes are team-wide

    def test_a_claim_of_a_deactivated_company_cannot_be_linked(self) -> None:
        claim = self.research(self.status_field, "Active", company=self.other_company)
        Company.remove(self.other_company.pk)
        self.assertEqual(self.write(evidence_claim_ids=[claim.pk]).status_code, 400)


class ThreadTests(NoteApiTestCase):
    def test_a_reply_belongs_to_the_same_company_and_counts_on_its_parent(self) -> None:
        parent = self.note("Asked for pricing")
        reply = self.write("Sent the price list", parent_note_id=parent.pk)
        self.assertEqual(reply.status_code, 201, reply.content)
        self.assertEqual(reply.json()["data"]["parentNoteId"], parent.pk)
        self.assertEqual(self.get("notes-note-get", note_id=parent.pk).json()["data"]["replyCount"], 1)

    def test_replies_go_one_level_deep(self) -> None:
        parent = self.note("Asked for pricing")
        reply = self.note("Sent it", parent_note_id=parent.pk)
        response = self.write("Thanks", parent_note_id=reply.pk)
        self.assertEqual(response.status_code, 409, response.content)
        self.assertIn("one level", response.json()["message"])

    def test_a_reply_must_be_about_the_same_company(self) -> None:
        parent = self.note("Asked for pricing")
        response = self.post("notes-note-create", {"company_id": self.other_company.pk, "content": "x", "parent_note_id": parent.pk})
        self.assertEqual(response.status_code, 409, response.content)

    def test_one_thread_or_only_top_level_notes_can_be_listed(self) -> None:
        first = self.note("First")
        second = self.note("Second")
        self.note("Reply to first", parent_note_id=first.pk)
        self.note("Another reply to first", parent_note_id=first.pk)
        self.assertEqual(sorted(self.names(self.get("notes-note-get-all", top_level_only="true"))), ["First", "Second"])
        self.assertEqual(sorted(self.names(self.get("notes-note-get-all", parent_note_id=first.pk))), ["Another reply to first", "Reply to first"])
        rows = {r["content"]: r for r in self.get("notes-note-get-all", top_level_only="true").json()["data"]["data"]}
        self.assertEqual((rows["First"]["replyCount"], rows["Second"]["replyCount"]), (2, 0))
        self.assertTrue(second.pk)

    def test_a_deleted_reply_no_longer_counts(self) -> None:
        parent = self.note("Parent")
        reply = self.note("Reply", parent_note_id=parent.pk)
        self.delete("notes-note-delete", note_id=reply.pk)
        self.assertEqual(self.get("notes-note-get", note_id=parent.pk).json()["data"]["replyCount"], 0)

    def test_a_note_with_replies_cannot_be_deleted(self) -> None:
        parent = self.note("Parent")
        self.note("Reply", author=self.other_sales, parent_note_id=parent.pk)
        response = self.delete("notes-note-delete", note_id=parent.pk)
        self.assertEqual(response.status_code, 409, response.content)
        self.assertTrue(Note.objects.get(pk=parent.pk).is_active)


class GetNoteApiTests(NoteApiTestCase):
    def test_a_note_comes_back_in_camel_case_with_its_claims(self) -> None:
        claim = self.research(self.status_field, "Active")
        note = self.note("Seen on site", contact_id=self.contact.pk)
        self.edit(note.pk, evidence_claim_ids=[claim.pk])
        response = self.get("notes-note-get", note_id=note.pk)
        self.assertEqual(response.status_code, 200, response.content)
        data = response.json()["data"]
        self.assertEqual((data["noteId"], data["content"], data["contactName"], data["evidenceClaimIds"]), (note.pk, "Seen on site", "Pat Example", [claim.pk]))
        self.assertEqual(response.json()["message"], "Note fetched")

    def test_values_selects_fields_and_refuses_unknown_names(self) -> None:
        note = self.note("Seen on site")
        self.assertEqual(self.get("notes-note-get", note_id=note.pk, values="noteId,content").json()["data"],
                         {"noteId": note.pk, "content": "Seen on site"})
        self.assertEqual(self.get("notes-note-get", note_id=note.pk, values="evidenceClaimIds").json()["data"], {"evidenceClaimIds": []})
        for values in ("password", "created_by", "isActive"):
            with self.subTest(values=values):
                self.assertEqual(self.get("notes-note-get", note_id=note.pk, values=values).status_code, 400)

    def test_a_missing_or_deactivated_note_or_company_is_a_404(self) -> None:
        gone = self.note("Gone")
        Note.remove(gone.pk, self.user)
        elsewhere = self.note("Elsewhere", company=self.other_company)
        Company.remove(self.other_company.pk)
        for note_id in (999999, gone.pk, elsewhere.pk):
            with self.subTest(note_id=note_id):
                self.assertEqual(self.get("notes-note-get", note_id=note_id).status_code, 404)

    def test_any_signed_in_user_can_read_any_active_note(self) -> None:
        note = self.note("Team knowledge", author=self.other_sales)
        self.assertEqual(self.get("notes-note-get", note_id=note.pk).status_code, 200)

    def test_the_id_is_required(self) -> None:
        for params in ({}, {"note_id": "x"}, {"note_id": 0}):
            with self.subTest(params=params):
                self.assertEqual(self.get("notes-note-get", **params).status_code, 400)


class NotesOfADeactivatedCompanyTests(NoteApiTestCase):
    """Once a company is deactivated its notes are gone for every endpoint: changing one must be a 404, not a write
    followed by an error (found in S12, a bug in the first version of S11)."""

    def test_a_note_of_a_deactivated_company_cannot_be_changed_or_deleted(self) -> None:
        note = self.note("Elsewhere", company=self.other_company)
        Company.remove(self.other_company.pk)
        self.assertEqual(self.edit(note.pk, content="Changed").status_code, 404)
        self.assertEqual(self.delete("notes-note-delete", note_id=note.pk).status_code, 404)
        stored = Note.objects.get(pk=note.pk)
        self.assertEqual((stored.content, stored.is_active), ("Elsewhere", True))


class ListNotesApiTests(NoteApiTestCase):
    def test_an_empty_list_is_one_empty_page(self) -> None:
        self.assertEqual(self.get("notes-note-get-all").json()["data"], {"data": [], "presentPage": 1, "totalPage": 1, "totalCount": 0})

    def test_newest_first_with_paging(self) -> None:
        for number in range(5):
            self.note(f"Note {number}")
        first = self.get("notes-note-get-all", limit=2)
        data = first.json()["data"]
        self.assertEqual(self.names(first), ["Note 4", "Note 3"])
        self.assertEqual((data["presentPage"], data["totalPage"], data["totalCount"]), (1, 3, 5))
        self.assertIn("page_num=2", data["nextPageUrl"])
        self.assertEqual(self.names(self.get("notes-note-get-all", limit=2, page_num=3)), ["Note 0"])
        self.assertEqual(self.get("notes-note-get-all", limit=2, page_num=4).status_code, 400)

    def test_named_filters_combine_and_blank_ones_are_ignored(self) -> None:
        self.note("Call", note_type="CALL", contact_id=self.contact.pk)
        self.note("Objection", note_type="OBJECTION")
        self.note("Elsewhere", company=self.other_company, note_type="CALL")
        cases = [({"company_id": self.company.pk}, ["Objection", "Call"]), ({"note_type": "CALL"}, ["Elsewhere", "Call"]),
                 ({"company_id": self.company.pk, "note_type": "CALL"}, ["Call"]), ({"contact_id": self.contact.pk}, ["Call"]),
                 ({"created_by_id": self.user.pk}, ["Elsewhere", "Objection", "Call"]), ({"created_by_id": self.manager.pk}, []),
                 ({"company_id": "", "note_type": "", "verification_status": "", "contact_id": ""}, ["Elsewhere", "Objection", "Call"])]
        for params, expected in cases:
            with self.subTest(params=params):
                self.assertEqual(self.names(self.get("notes-note-get-all", **params)), expected)

    def test_conflicting_notes_stay_visible_and_can_be_filtered(self) -> None:
        self.note("Fine")
        self.write("Contradicts the registry", verification_status="CONFLICTING")
        self.assertEqual(len(self.names(self.get("notes-note-get-all"))), 2)
        conflicting = self.get("notes-note-get-all", verification_status="CONFLICTING")
        self.assertEqual(self.names(conflicting), ["Contradicts the registry"])
        self.assertEqual(conflicting.json()["data"]["data"][0]["verificationStatus"], "CONFLICTING")

    def test_notes_about_one_claim(self) -> None:
        claim = self.research(self.status_field, "Active")
        self.note("About the claim", about_claim_id=claim.pk)
        self.note("About nothing")
        self.assertEqual(self.names(self.get("notes-note-get-all", about_claim_id=claim.pk)), ["About the claim"])

    def test_bad_filters_are_refused(self) -> None:
        for params in ({"note_type": "RANT"}, {"verification_status": "MAYBE"}, {"company_id": "x"}, {"contact_id": 0},
                       {"filter_key": "password", "filter_value": "x"}, {"filter_key": "content", "filter_value": "x"}, {"sort_by": "nope"}):
            with self.subTest(params=params):
                self.assertEqual(self.get("notes-note-get-all", **params).status_code, 400)

    def test_search_sort_and_values(self) -> None:
        self.note("Wants a QUOTE for tote bags")
        self.note("Sample feedback was good")
        self.assertEqual(self.names(self.get("notes-note-get-all", search_key="quote")), ["Wants a QUOTE for tote bags"])
        self.assertEqual(self.names(self.get("notes-note-get-all", sort_by="createdAt")), ["Wants a QUOTE for tote bags", "Sample feedback was good"])
        row = self.get("notes-note-get-all", values="noteId,verificationStatus").json()["data"]["data"][0]
        self.assertEqual(set(row), {"noteId", "verificationStatus"})

    def test_every_row_has_its_reply_and_claim_counts(self) -> None:
        claim = self.research(self.status_field, "Active")
        note = self.note("Seen")
        self.edit(note.pk, evidence_claim_ids=[claim.pk])
        self.note("Reply one", parent_note_id=note.pk)
        self.note("Reply two", parent_note_id=note.pk)
        row = [r for r in self.get("notes-note-get-all", top_level_only="true").json()["data"]["data"]][0]
        self.assertEqual((row["replyCount"], row["evidenceClaimCount"]), (2, 1))  # not multiplied by each other

    def test_dates_bound_the_list(self) -> None:
        self.note("Today")
        today = timezone.now().strftime("%d-%m-%y")
        yesterday = (timezone.now() - timedelta(days=1)).strftime("%d-%m-%y")
        self.assertEqual(self.names(self.get("notes-note-get-all", from_date=today)), ["Today"])
        self.assertEqual(self.names(self.get("notes-note-get-all", to_date=yesterday)), [])

    def test_a_missing_company_is_a_404_and_a_deactivated_companys_notes_never_appear(self) -> None:
        self.note("Hidden", company=self.other_company)
        self.note("Kept")
        self.assertEqual(self.get("notes-note-get-all", company_id=999999).status_code, 404)
        Company.remove(self.other_company.pk)
        self.assertEqual(self.get("notes-note-get-all", company_id=self.other_company.pk).status_code, 404)
        self.assertEqual(self.names(self.get("notes-note-get-all")), ["Kept"])

    def test_deleted_notes_are_not_listed_but_remain_for_audit(self) -> None:
        gone = self.note("Gone")
        self.note("Kept")
        self.delete("notes-note-delete", note_id=gone.pk)
        self.assertEqual(self.names(self.get("notes-note-get-all")), ["Kept"])
        self.assertTrue(Note.objects.filter(pk=gone.pk, is_active=False).exists())

    def test_the_number_of_queries_does_not_grow_with_the_rows(self) -> None:
        claim = self.research(self.status_field, "Active")
        for number in range(3):
            self.note(f"Small {number}", contact_id=self.contact.pk)
        with CaptureQueriesContext(connection) as small:
            self.get("notes-note-get-all")
        for number in range(12):
            note = self.note(f"Large {number}", contact_id=self.contact.pk)
            self.edit(note.pk, evidence_claim_ids=[claim.pk])
        with CaptureQueriesContext(connection) as large:
            self.get("notes-note-get-all", limit=50)
        self.assertEqual(len(small), len(large))


class UpdateNoteApiTests(NoteApiTestCase):
    def test_only_the_author_can_update_even_a_manager_or_admin(self) -> None:
        note = self.note("Mine")
        for email in ("other.sales@example.com", "manager@example.com", "admin@example.com"):
            with self.subTest(email=email):
                self.sign_in_as(email)
                response = self.edit(note.pk, content="Changed")
                self.assertEqual(response.status_code, 403, response.content)
                self.assertIn("author", response.json()["message"])
        self.assertEqual(Note.objects.get(pk=note.pk).content, "Mine")

    def test_the_author_changes_only_what_is_sent(self) -> None:
        note = self.note("Mine", note_type="CALL", contact_id=self.contact.pk)
        with self.assertLogs(NOTE_LOGGER, level="INFO") as logs:
            response = self.edit(note.pk, content="Changed", note_type="MEETING")
        self.assertEqual(response.status_code, 200, response.content)
        data = response.json()["data"]
        self.assertEqual((data["content"], data["noteType"], data["contactId"]), ("Changed", "MEETING", self.contact.pk))
        self.assertNotIn("Changed", " ".join(logs.output))
        self.assertIn("content", " ".join(logs.output))

    def test_links_can_be_removed_with_null_but_the_body_cannot_be_cleared(self) -> None:
        action = Action.create(self.company.pk, "x", "CALL", self.user.pk)
        claim = self.research(self.status_field, "Active")
        note = self.note("Mine", contact_id=self.contact.pk, action_id=action.pk, about_claim_id=claim.pk)
        data = self.edit(note.pk, contact_id=None, action_id=None, about_claim_id=None).json()["data"]
        for cleared in ("contactId", "actionId", "aboutClaimId", "contactName"):
            self.assertIsNone(data[cleared], cleared)
        for fields in ({"content": None}, {"content": "  "}, {"note_type": None}, {"verification_status": None}):
            with self.subTest(fields=fields):
                self.assertEqual(self.edit(note.pk, **fields).status_code, 400)

    def test_the_claims_are_replaced_as_a_set(self) -> None:
        first = self.research(self.status_field, "Active")
        second = self.research(self.model_field, "Retailer", source=make_source(SourceType.NEWS_PRESS))
        note = self.note("Mine")
        self.assertEqual(self.edit(note.pk, evidence_claim_ids=[first.pk, second.pk]).json()["data"]["evidenceClaimIds"], [first.pk, second.pk])
        self.assertEqual(self.edit(note.pk, evidence_claim_ids=[second.pk]).json()["data"]["evidenceClaimIds"], [second.pk])
        self.assertEqual(self.edit(note.pk, evidence_claim_ids=[]).json()["data"]["evidenceClaimIds"], [])
        self.assertEqual(EvidenceClaim.objects.count(), 2)  # linking and unlinking never touch the claims

    def test_a_note_cannot_stay_verified_without_its_verified_claim(self) -> None:
        claim = self.verified_claim()
        note = Note.create(self.company.pk, "Mine", self.user.pk, evidence_claim_ids=[claim.pk], verification_status="VERIFIED")
        response = self.edit(note.pk, evidence_claim_ids=[])
        self.assertEqual(response.status_code, 409, response.content)
        self.assertEqual(Note.claim_ids(note.pk), [claim.pk])  # the unlink was rolled back
        self.assertEqual(self.edit(note.pk, evidence_claim_ids=[], verification_status="USER_PROVIDED").status_code, 200)

    def test_a_note_becomes_verified_only_through_a_linked_verified_claim(self) -> None:
        note = self.note("Mine")
        self.assertEqual(self.edit(note.pk, verification_status="VERIFIED").status_code, 409)
        claim = self.verified_claim()
        self.assertEqual(self.edit(note.pk, verification_status="VERIFIED", evidence_claim_ids=[claim.pk]).json()["data"]["verificationStatus"], "VERIFIED")

    def test_a_note_cannot_change_company_author_or_thread(self) -> None:
        parent = self.note("Parent")
        note = self.note("Mine")
        response = self.edit(note.pk, content="Changed", company_id=self.other_company.pk, created_by_id=self.manager.pk,
                             parent_note_id=parent.pk, is_active=False)
        self.assertEqual(response.status_code, 200, response.content)
        note.refresh_from_db()
        self.assertEqual((note.company_id, note.created_by_id, note.parent_note_id, note.is_active), (self.company.pk, self.user.pk, None, True))

    def test_links_to_another_company_or_missing_things_are_refused(self) -> None:
        note = self.note("Mine")
        self.assertEqual(self.edit(note.pk, contact_id=self.other_contact.pk).status_code, 409)
        self.assertEqual(self.edit(note.pk, contact_id=999999).status_code, 400)
        self.assertEqual(self.edit(note.pk, evidence_claim_ids=[999999]).status_code, 400)

    def test_an_update_that_changes_nothing_is_refused(self) -> None:
        self.assertEqual(self.edit(self.note("Mine").pk).status_code, 400)

    def test_a_missing_note_is_a_404_for_everyone(self) -> None:
        self.sign_in_as("manager@example.com")
        self.assertEqual(self.edit(999999, content="x").status_code, 404)

    def test_the_activity_log_has_field_names_and_no_body(self) -> None:
        note = self.note("Mine")
        self.edit(note.pk, content=SECRET_BODY)
        entry = ActivityLog.objects.filter(model="Note", action="Update").first()
        self.assertEqual((entry.user_id, entry.method), (self.user.pk, "PUT"))
        self.assertIn("content", entry.details["fields"])
        self.assertNotIn("Priya", str(entry.details))


class DeleteNoteApiTests(NoteApiTestCase):
    def test_the_author_deactivates_a_note(self) -> None:
        note = self.note("Mine")
        with self.assertLogs(NOTE_LOGGER, level="INFO"):
            response = self.delete("notes-note-delete", note_id=note.pk)
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json(), {"status": True, "message": "Note deleted"})
        self.assertFalse(Note.objects.get(pk=note.pk).is_active)
        self.assertEqual(self.get("notes-note-get", note_id=note.pk).status_code, 404)

    def test_nobody_else_can_delete_not_even_an_admin(self) -> None:
        note = self.note("Mine")
        for email in ("other.sales@example.com", "manager@example.com", "admin@example.com"):
            with self.subTest(email=email):
                self.sign_in_as(email)
                self.assertEqual(self.delete("notes-note-delete", note_id=note.pk).status_code, 403)
        self.assertTrue(Note.objects.get(pk=note.pk).is_active)

    def test_deleting_twice_or_deleting_nothing(self) -> None:
        note = self.note("Mine")
        self.assertEqual(self.delete("notes-note-delete", note_id=note.pk).status_code, 200)
        self.assertEqual(self.delete("notes-note-delete", note_id=note.pk).status_code, 404)
        self.assertEqual(self.delete("notes-note-delete", note_id=999999).status_code, 404)
        self.assertEqual(self.delete("notes-note-delete").status_code, 400)

    def test_the_deletion_is_in_the_activity_log(self) -> None:
        note = self.note("Mine")
        self.delete("notes-note-delete", note_id=note.pk)
        self.assertTrue(ActivityLog.objects.filter(model="Note", action="Update", end_point="/api/v1/notes-actions/note/delete/").exists())


class InternalNotesStayInternalTests(NoteApiTestCase):
    def test_a_note_never_appears_in_evidence_and_never_becomes_a_claim(self) -> None:
        self.write(SECRET_BODY, note_type="REQUIREMENT")
        self.assertFalse(EvidenceClaim.objects.exists())
        for name, params in (("evidence-claim-get-all", {}), ("evidence-profile-get", {"company_id": self.company.pk}), ("evidence-conflict-get-all", {})):
            with self.subTest(endpoint=name):
                self.assertNotIn("Priya", self.get(name, **params).content.decode())
        self.assertNotIn("Priya", self.get("companies-company-get", company_id=self.company.pk).content.decode())
