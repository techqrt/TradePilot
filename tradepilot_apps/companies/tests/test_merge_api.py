from unittest import mock

from django.utils import timezone

from tradepilot_apps.companies.models import Company, CompanyAlias, Contact
from tradepilot_apps.companies.tests.api_base import CompaniesApiTestCase
from tradepilot_apps.evidence.models import EvidenceClaim
from tradepilot_apps.evidence.tests.factories import make_claim, make_definition
from tradepilot_apps.notes_actions.models import Action, Note
from tradepilot_apps.research.models import ResearchGap, ResearchRun


class MergeTestCase(CompaniesApiTestCase):
    """Signed in as a manager. `keep` survives, `dupe` is hidden."""

    def setUp(self) -> None:
        super().setUp()
        self.keep = self.make_company("Acme Widgets", country_code="US")
        self.dupe = self.make_company("ACME Widgets Ltd")
        self.field = make_definition("identity.note", cardinality="MANY")
        self.sign_in_as(self.manager.email)

    def merge(self, **extra):
        return self.put("companies-company-merge", {"survivor_id": self.keep.pk, "duplicate_id": self.dupe.pk, **extra})

    def preview(self):
        return self.get("companies-company-merge-preview", survivor_id=self.keep.pk, duplicate_id=self.dupe.pk)

    def claim(self):
        return make_claim(self.dupe, self.field, "v")

    def note(self, company=None, **kwargs) -> Note:
        return Note.create((company or self.dupe).pk, "body", self.user.pk, **kwargs)

    def where(self, row):
        row.refresh_from_db()
        return row.company_id


class WhoMayMergeTests(MergeTestCase):
    def test_only_managers_and_admins(self) -> None:
        self.sign_in_as(self.user.email)
        self.assertEqual((self.merge().status_code, self.preview().status_code), (403, 403))
        self.sign_in_as(self.admin.email)
        self.assertEqual(self.merge().status_code, 200)
        self.sign_out()
        self.assertEqual(self.merge().status_code, 401)

    def test_refusals(self) -> None:
        same = self.put("companies-company-merge", {"survivor_id": self.keep.pk, "duplicate_id": self.keep.pk})
        self.assertEqual(same.status_code, 409)
        self.assertIn("itself", same.content.decode())
        self.assertEqual(self.put("companies-company-merge", {"survivor_id": self.keep.pk, "duplicate_id": 99999}).status_code, 404)
        self.assertEqual(self.put("companies-company-merge", {"survivor_id": self.keep.pk}).status_code, 400)
        gone = self.make_company("Gone")
        Company.remove(gone.pk)
        self.assertEqual(self.put("companies-company-merge", {"survivor_id": gone.pk, "duplicate_id": self.dupe.pk}).status_code, 404)
        self.assertEqual(self.merge().status_code, 200)
        again = self.merge()
        self.assertEqual(again.status_code, 409)
        self.assertIn("already merged", again.content.decode())
        reverse = self.put("companies-company-merge", {"survivor_id": self.dupe.pk, "duplicate_id": self.keep.pk})
        self.assertEqual(reverse.status_code, 409)

    def test_a_research_run_in_progress_blocks_it_for_either_company(self) -> None:
        for company in (self.dupe, self.keep):
            run = ResearchRun.objects.create(company=company, objective="o", max_source_queries=5, requested_by=self.user)
            response = self.merge()
            self.assertEqual(response.status_code, 409, response.content)
            self.assertIn("research run", response.content.decode())
            self.assertEqual(self.preview().json()["data"]["blockers"], [response.json()["error"][0]])
            ResearchRun.objects.filter(pk=run.pk).update(status="CANCELLED", finished_at=timezone.now())
        self.assertEqual(self.merge().status_code, 200)


class WhatMovesTests(MergeTestCase):
    def test_contacts_followups_and_notes_move_and_the_old_record_is_hidden(self) -> None:
        contact = self.make_contact(self.dupe, "Pat Example", email="pat@example.com")
        action = Action.create(self.dupe.pk, "Call", "CALL", self.user.pk, contact_id=contact.pk)
        note = self.note(contact_id=contact.pk)
        reply = self.note(parent_note_id=note.pk)
        response = self.merge()
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["data"], {
            "survivorId": self.keep.pk, "survivorName": "Acme Widgets", "duplicateId": self.dupe.pk, "duplicateName": "ACME Widgets Ltd",
            "contactsMoving": 1, "contactsStayingBehind": 0, "doNotContactCarried": 0, "notesMoving": 2, "notesStayingBehind": 0,
            "followUpsMoving": 1, "nameBecomesAlias": True, "blockers": []})
        self.assertEqual([self.where(row) for row in (contact, action, note, reply)], [self.keep.pk] * 4)
        self.dupe.refresh_from_db()
        self.assertEqual((self.dupe.is_active, self.dupe.merged_into_id), (False, self.keep.pk))
        self.assertEqual(self.get("companies-company-get", company_id=self.dupe.pk).status_code, 404)
        self.assertEqual(self.put("companies-company-restore", {"company_id": self.dupe.pk}).status_code, 409)
        listed = self.get("companies-contact-get-all", company_id=self.keep.pk).json()["data"]["data"]
        self.assertEqual([row["fullName"] for row in listed], ["Pat Example"])

    def test_followups_keep_their_assignee_status_and_dates(self) -> None:
        from tradepilot_apps.notes_actions.tests.base import DUE
        action = Action.create(self.dupe.pk, "Call", "CALL", self.user.pk, status="OPEN", assigned_to_id=self.other_sales.pk, due_at=DUE)
        self.merge()
        action.refresh_from_db()
        self.assertEqual((action.company_id, action.assigned_to_id, action.status, action.due_at, action.created_by_id),
                         (self.keep.pk, self.other_sales.pk, "OPEN", DUE, self.user.pk))

    def test_a_contact_with_an_email_the_survivor_has_stays_behind_and_its_records_follow_the_survivors_contact(self) -> None:
        mine = self.make_contact(self.keep, "Pat Keep", email="Pat@Example.com")
        theirs = self.make_contact(self.dupe, "Pat Dupe", email="pat@example.com")
        other = self.make_contact(self.dupe, "Sam Dupe", email="sam@example.com")
        action = Action.create(self.dupe.pk, "Call", "CALL", self.user.pk, contact_id=theirs.pk)
        note = self.note(contact_id=theirs.pk)
        data = self.merge().json()["data"]
        self.assertEqual((data["contactsMoving"], data["contactsStayingBehind"]), (1, 1))
        self.assertEqual((self.where(theirs), self.where(other), self.where(mine)), (self.dupe.pk, self.keep.pk, self.keep.pk))
        for row in (action, note):
            row.refresh_from_db()
            self.assertEqual((row.company_id, row.contact_id), (self.keep.pk, mine.pk))

    def test_do_not_contact_is_kept_and_carried_to_the_survivors_copy(self) -> None:
        mine = self.make_contact(self.keep, "Pat Keep", email="pat@example.com")
        self.make_contact(self.dupe, "Pat Dupe", email="pat@example.com", do_not_contact=True)
        moved = self.make_contact(self.dupe, "Sam Dupe", email="sam@example.com", do_not_contact=True)
        self.assertEqual(self.preview().json()["data"]["doNotContactCarried"], 1)
        self.assertEqual(self.merge().json()["data"]["doNotContactCarried"], 1)
        for row in (mine, moved):
            row.refresh_from_db()
            self.assertEqual((row.company_id, row.do_not_contact), (self.keep.pk, True))

    def test_a_flag_the_survivors_copy_already_has_is_not_counted_as_carried(self) -> None:
        self.make_contact(self.keep, "Pat Keep", email="pat@example.com", do_not_contact=True)
        self.make_contact(self.dupe, "Pat Dupe", email="pat@example.com", do_not_contact=True)
        self.assertEqual(self.merge().json()["data"]["doNotContactCarried"], 0)

    def test_deleted_followups_and_notes_move_too_but_are_not_counted(self) -> None:
        action = Action.create(self.dupe.pk, "Call", "CALL", self.user.pk)
        Action.remove(action.pk, self.user)
        note = self.note()
        Note.remove(note.pk, self.user)
        data = self.merge().json()["data"]
        self.assertEqual((data["followUpsMoving"], data["notesMoving"]), (0, 0))
        self.assertEqual((self.where(action), self.where(note)), (self.keep.pk, self.keep.pk))

    def test_inactive_contacts_move_with_their_history(self) -> None:
        old = self.make_contact(self.dupe, "Old Contact", email="old@example.com")
        action = Action.create(self.dupe.pk, "Call", "CALL", self.user.pk, contact_id=old.pk)
        Contact.remove(old.pk)
        self.merge()
        self.assertEqual((self.where(old), self.where(action)), (self.keep.pk, self.keep.pk))
        self.assertEqual(Action.objects.get(pk=action.pk).contact_id, old.pk)


class EvidenceStaysTests(MergeTestCase):
    def test_notes_tied_to_evidence_stay_with_their_whole_thread(self) -> None:
        claim = self.claim()
        linked = self.note(evidence_claim_ids=[claim.pk])
        reply = self.note(parent_note_id=linked.pk)
        about = self.note(about_claim_id=claim.pk)
        quiet = self.note()
        quiet_reply = self.note(parent_note_id=quiet.pk)
        late = self.note()
        late_reply = self.note(parent_note_id=late.pk, evidence_claim_ids=[claim.pk])  # a tied reply keeps its whole thread behind
        self.assertEqual(self.preview().json()["data"]["notesMoving"], 2)
        data = self.merge().json()["data"]
        self.assertEqual((data["notesMoving"], data["notesStayingBehind"]), (2, 5))
        self.assertEqual([self.where(n) for n in (linked, reply, about, late, late_reply)], [self.dupe.pk] * 5)
        self.assertEqual([self.where(n) for n in (quiet, quiet_reply)], [self.keep.pk] * 2)

    def test_everything_resting_on_evidence_stays_and_the_survivor_is_unchanged(self) -> None:
        claim = self.claim()
        gap = ResearchGap.objects.create(company=self.dupe, reason="UNKNOWN", description="d")
        before = Company.objects.filter(pk=self.keep.pk).values().get()
        self.merge()
        self.assertEqual((EvidenceClaim.objects.get(pk=claim.pk).company_id, ResearchGap.objects.get(pk=gap.pk).company_id),
                         (self.dupe.pk, self.dupe.pk))
        after = Company.objects.filter(pk=self.keep.pk).values().get()
        self.assertEqual({k: v for k, v in after.items() if k != "updated_at"}, {k: v for k, v in before.items() if k != "updated_at"})


class AliasTests(MergeTestCase):
    def test_the_other_name_becomes_a_person_entered_alias(self) -> None:
        self.merge()
        alias = CompanyAlias.objects.get(company=self.keep)
        self.assertEqual((alias.value, alias.alias_type, alias.verification_status), ("ACME Widgets Ltd", "TRADING_NAME", "USER_PROVIDED"))
        found = self.get("companies-company-get-all", search_key="widgets ltd").json()["data"]["data"]
        self.assertEqual([row["companyId"] for row in found], [self.keep.pk])

    def test_a_name_the_survivor_already_has_is_not_added_twice(self) -> None:
        CompanyAlias.objects.create(company=self.keep, alias_type="BRAND", value="acme widgets ltd")
        data = self.preview().json()["data"]
        self.assertFalse(data["nameBecomesAlias"])
        self.merge()
        self.assertEqual(CompanyAlias.objects.filter(company=self.keep).count(), 1)

    def test_a_duplicate_named_like_the_survivor_adds_nothing(self) -> None:
        twin = self.make_company("acme widgets")
        self.assertEqual(self.put("companies-company-merge", {"survivor_id": self.keep.pk, "duplicate_id": twin.pk}).status_code, 200)
        self.assertEqual(CompanyAlias.objects.filter(company=self.keep).count(), 0)


class PreviewAndAtomicityTests(MergeTestCase):
    def test_a_preview_changes_nothing_and_matches_the_merge(self) -> None:
        self.make_contact(self.dupe, "Pat", email="pat@example.com")
        self.note()
        Action.create(self.dupe.pk, "Call", "CALL", self.user.pk)
        counts = lambda: (Contact.objects.filter(company=self.dupe).count(), Note.objects.filter(company=self.dupe).count(),
                          CompanyAlias.objects.count(), Company.objects.filter(is_active=True).count())
        before = counts()
        preview = self.preview().json()["data"]
        self.assertEqual(counts(), before)
        self.assertEqual(self.merge().json()["data"], preview)

    def test_a_failure_part_way_leaves_everything_where_it_was(self) -> None:
        contact = self.make_contact(self.dupe, "Pat", email="pat@example.com")
        note = self.note()
        with mock.patch.object(Company, "mark_merged", side_effect=RuntimeError("boom")):
            self.client.raise_request_exception = False
            self.assertEqual(self.merge().status_code, 500)
        self.assertEqual((self.where(contact), self.where(note), CompanyAlias.objects.count()), (self.dupe.pk, self.dupe.pk, 0))
        self.dupe.refresh_from_db()
        self.assertEqual((self.dupe.is_active, self.dupe.merged_into_id), (True, None))
