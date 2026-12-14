import logging
from unittest import mock

import httpx
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import resolve, reverse

from tradepilot_apps.activity_log.models import ActivityLog
from tradepilot_apps.common.models import ScoreDimension, SourceType, VerificationStatus
from tradepilot_apps.common.tests.test_route_guard import ROUTES
from tradepilot_apps.companies.models import LegalEntity
from tradepilot_apps.dictionary.models import DataType, OwnerType
from tradepilot_apps.evidence.models import ConflictSet
from tradepilot_apps.evidence.services.evidence_intake import EvidenceIntake
from tradepilot_apps.evidence.tests.factories import NOW, make_definition, make_source
from tradepilot_apps.notes_actions.models import Action
from tradepilot_apps.notes_actions.services.suggestion_intake import SuggestionIntake
from tradepilot_apps.notes_actions.tests.test_suggestion_intake import IntakeTestCase
from tradepilot_apps.research.providers import gleif
from tradepilot_apps.research.services.limits import LocalStore, ProviderGuard
from tradepilot_apps.research.tests.helpers import ResearchSwitchedOn
from tradepilot_apps.research.tests.test_gleif import BASE, LEI_A, item
from tradepilot_apps.scoring.models import FitConfig, ScoringConfig
from tradepilot_apps.scoring.tests.base import even_weights

# Everything a person types into a free-text box carries one of these. If a log line or an activity-log row ever holds
# one of them, personal data has leaked into operations tooling.
from tradepilot_apps.research.models import ResearchGap
MARKS = {
    "name": "Priya Privatename",
    "email": "priya.private@example.com",
    "phone": "+44 7700 900123",
    "note": "mark-note-wants-500-units",
    "subject": "mark-subject-quote-for-priya",
    "message": "mark-message-call-her-after-six",
    "outcome": "mark-outcome-she-was-rude",
    "reason": "mark-reason-not-a-fit",
    "decision": "mark-decision-registry-is-right",
    "stage": "mark-stage-negotiating-with-priya",
    "body": "mark-body-pitch-the-buyer",
    "score": "mark-score-priya-seems-keen",
    "criteria": "mark-criteria-for-priya-buyers",
    "evidence": "mark-evidence-priya-told-me",
}


class PrivacySweepTests(ResearchSwitchedOn, IntakeTestCase):
    """One pass over every endpoint that takes free text or personal data, with the root logger and the activity log
    watched. The per-endpoint tests check their own log line; this proves the whole product keeps the rule."""

    def setUp(self) -> None:
        super().setUp()
        self.prepare_research()
        make_definition("internal.next_step", label="Next step", owner_type=OwnerType.SALES, module="INTERNAL_RELATIONSHIP")
        found = lambda request: (httpx.Response(200, json={"data": [item(LEI_A, self.company.display_name)]})
                                 if request.url.path.endswith("lei-records") else httpx.Response(404, json={}))
        client = gleif.GleifClient(BASE, transport=httpx.MockTransport(found))
        guard = ProviderGuard(LocalStore(), 1000, prefix="test:sweep")
        for name, value in (("build_gleif_client", lambda: client), ("default_gleif_guard", lambda: guard)):
            patcher = mock.patch.object(gleif, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.writes: list[tuple[str, int, int]] = []  # (route, status, activity rows the request added)

    def _written(self, send, name: str, *args, **kwargs):
        before = ActivityLog.objects.count()
        response = send(name, *args, **kwargs)
        self.writes.append((reverse(name).split("/api/v1/")[1], response.status_code, ActivityLog.objects.count() - before))
        return response

    def post(self, name, payload=None):
        return self._written(super().post, name, payload)

    def put(self, name, payload=None):
        return self._written(super().put, name, payload)

    def upload(self) -> int:
        """A file whose name and cells all carry marks."""
        content = f"Company,Contact,Email,Notes\n{MARKS['name']} Imports,{MARKS['name']},{MARKS['email']},{MARKS['note']}\n".encode()

        def send(name):
            return self.client.post(reverse(name), {"file": SimpleUploadedFile(f"{MARKS['name']}.csv", content)}, format="multipart")

        return self._written(send, "intake-import-create").json()["data"]["batchId"]

    def delete(self, name, **params):
        return self._written(super().delete, name, **params)

    def run_everything(self) -> None:
        self.confirm_identity()
        pat = self.post("companies-contact-create", {"company_id": self.company.pk, "full_name": MARKS["name"],
                                                      "email": MARKS["email"], "phone": MARKS["phone"]}).json()["data"]["contactId"]
        self.put("companies-contact-update", {"contact_id": pat, "phone": MARKS["phone"] + "1", "job_title": MARKS["note"]})
        note = self.post("notes-note-create", {"company_id": self.company.pk, "content": MARKS["note"], "contact_id": pat}).json()["data"]["noteId"]
        reply = self.post("notes-note-create", {"company_id": self.company.pk, "content": MARKS["note"] + "-reply", "parent_note_id": note}).json()["data"]["noteId"]
        self.put("notes-note-update", {"note_id": note, "content": MARKS["note"] + "-edited"})
        action = self.post("notes-action-create", {
            "company_id": self.company.pk, "contact_id": pat, "action_type": "EMAIL", "title": MARKS["subject"], "subject": MARKS["subject"],
            "message": MARKS["message"], "status": "OPEN", "assigned_to_id": self.user.pk, "due_at": "2030-01-01T09:00:00Z"}).json()["data"]["actionId"]
        self.put("notes-action-update", {"action_id": action, "message": MARKS["message"] + "-edited"})
        self.put("notes-action-update-status", {"action_id": action, "status": "CANCELLED"})
        self.put("notes-action-update-status", {"action_id": action, "status": "OPEN", "outcome_note": MARKS["outcome"]})
        with self.settings(EMAIL_READY=True):  # the follow-up really goes to the contact (the test mail outbox)
            self.put("notes-action-send", {"action_id": action})
        self.post("notes-action-create", {"company_id": self.company.pk, "action_type": "CALL", "status": "DONE", "outcome": "INTERESTED",
                                          "outcome_note": MARKS["outcome"], "contact_id": pat})
        accepted = SuggestionIntake.store(self.draft(dedupe_key="a", body=MARKS["body"])).suggestion
        dismissed = SuggestionIntake.store(self.draft(dedupe_key="b", body=MARKS["body"])).suggestion
        self.put("notes-suggestion-accept", {"suggestion_id": accepted.pk, "message": MARKS["message"], "title": MARKS["subject"]})
        self.put("notes-suggestion-dismiss", {"suggestion_id": dismissed.pk, "decision_reason": MARKS["reason"]})
        self.sign_in_as("manager@example.com")  # the company belongs to the admin, so a sales user may not edit its profile
        self.put("evidence-profile-field-update", {"company_id": self.company.pk, "field_key": "internal.next_step", "value": MARKS["stage"]})
        self.put("evidence-profile-field-clear", {"company_id": self.company.pk, "field_key": "internal.next_step"})
        self.sign_in()
        self.conflict()
        self.sign_in_as("manager@example.com")
        conflict = ConflictSet.objects.get(company=self.company)
        self.put("evidence-conflict-resolve", {"conflict_id": conflict.pk, "accept_as_unresolved": True, "note": MARKS["decision"]})
        self.put("evidence-conflict-reopen", {"conflict_id": conflict.pk, "note": MARKS["decision"] + "-again"})
        self.post("evidence-claim-create", {"company_id": self.company.pk, "field_key": "company.status",
                                             "value": MARKS["evidence"], "note": MARKS["evidence"] + "-note"})
        gap = ResearchGap.objects.create(company=self.company, reason="UNKNOWN", description="Not known")
        self.put("research-gap-close", {"gap_id": gap.pk, "status": "WONT_RESOLVE", "note": MARKS["evidence"] + "-gap"})
        source = make_source()
        quoted = EvidenceIntake.add_claim(
            company=self.company, definition=make_definition("company.to_confirm", label="To confirm"), value=MARKS["evidence"],
            source_type=source.source_type, source=source, supporting_evidence=MARKS["evidence"] + "-quote")
        self.post("evidence-claim-verify", {"claim_id": quoted.pk, "note": MARKS["decision"] + "-checked"})
        EvidenceIntake.add_claim(
            company=self.company, definition=make_definition("people.email_1", label="Email 1", data_type=DataType.EMAIL),
            value=MARKS["email"], source_type=SourceType.GOVERNMENT_REGISTRY, source=make_source(SourceType.GOVERNMENT_REGISTRY),
            supporting_evidence="quote", last_verified_at=NOW, verification_status=VerificationStatus.VERIFIED)
        self.put("companies-contact-verify", {"contact_id": pat})
        self.sign_in()
        self.sign_in_as("manager@example.com")
        self.put("companies-legal-entity-lookup", {"company_id": self.company.pk})
        entity = LegalEntity.objects.get(lei=LEI_A).pk
        for decision in ("confirm", "reject"):
            self.put(f"companies-legal-entity-{decision}", {"company_id": self.company.pk, "legal_entity_id": entity, "note": MARKS["decision"]})
        self.sign_in()
        extra = self.post("companies-company-create", {"display_name": "Second Example Co"}).json()["data"]["companyId"]
        self.put("companies-company-update", {"company_id": extra, "country_code": "GB"})
        self.sign_in_as("manager@example.com")  # the company belongs to the admin: only a manager may ask for research on it
        run = self.post("research-run-create", {"company_id": self.company.pk, "identity_override_reason": MARKS["reason"]}).json()["data"]["runId"]
        self.put("research-run-cancel", {"run_id": run})
        criteria = self.post("research-criteria-create", {"name": MARKS["criteria"], "questions": ["CHANNELS"], "sources": ["WEBSITE_FETCH"]}).json()["data"]["criteriaId"]
        self.put("research-criteria-update", {"criteria_id": criteria, "name": MARKS["criteria"] + "-renamed"})
        self.delete("research-criteria-delete", criteria_id=criteria)
        self.sign_in_as("admin@example.com")  # only an ADMIN activates a scoring config; then the company is scored on request
        config = ScoringConfig.objects.create(version=1, weights=even_weights(), formula_description=MARKS["body"])
        self.put("scoring-config-activate", {"config_id": config.pk})
        self.post("scoring-score-create", {"company_id": self.company.pk})
        fit = FitConfig.objects.create(version=1, weights={"MARKET": 30, "CATEGORY": 30, "CUSTOMER_TYPE": 15, "SIZE": 15, "PRICE": 10}, description=MARKS["body"])
        self.put("scoring-fit-config-activate", {"fit_config_id": fit.pk})
        self.post("scoring-fit-score-create", {"company_id": self.company.pk})
        self.post("scoring-score-create-manual", {
            "company_id": self.company.pk, "recommended_product": MARKS["score"], "pitch_angle": MARKS["score"] + "-pitch",
            "components": [{"dimension": name, "value": 50, "rationale": MARKS["score"]} for name in ScoreDimension.values]})
        self.sign_in()
        self.delete("notes-note-delete", note_id=reply)
        self.delete("notes-note-delete", note_id=note)
        self.delete("notes-action-delete", action_id=action)
        self.delete("companies-contact-delete", contact_id=pat)
        self.sign_in_as("manager@example.com")
        self.delete("companies-company-delete", company_id=extra)
        self.put("companies-company-restore", {"company_id": extra})
        twin = self.post("companies-company-create", {"display_name": MARKS["name"] + " Twin"}).json()["data"]["companyId"]
        self.get("companies-company-merge-preview", survivor_id=self.company.pk, duplicate_id=twin)
        self.put("companies-company-merge", {"survivor_id": self.company.pk, "duplicate_id": twin})
        capability = self.post("tanshu-capability-create", {"category": "Textiles", "product_name": "Cushion cover"}).json()["data"]["capabilityId"]
        self.put("tanshu-capability-update", {"capability_id": capability, "lead_time_days": 30})
        self.delete("tanshu-capability-delete", capability_id=capability)
        self.put("tanshu-profile-update", {"company_name": "Example Maker"})
        self.sign_in()
        batch = self.upload()
        self.put("intake-import-update-mapping", {"batch_id": batch, "mapping": {
            "company_name": "Company", "contact_name": "Contact", "contact_email": "Email", "note": "Notes"}})
        self.get("intake-import-row-get-all", batch_id=batch)
        self.assertEqual(self.put("intake-import-run", {"batch_id": batch}).json()["data"]["importedCount"], 1)
        self.delete("intake-import-delete", batch_id=self.upload())
        # Reads and refusals: free text typed into a filter or a bad request must not be echoed into the log either.
        for name, query in (("notes-note-get-all", {"search_key": MARKS["note"]}), ("companies-contact-get-all", {"company_id": self.company.pk, "search_key": MARKS["email"]}),
                            ("notes-timeline-get-all", {"company_id": self.company.pk}), ("notes-engagement-get", {"company_id": self.company.pk})):
            self.get(name, **query)
        self.post("notes-note-create", {"company_id": self.company.pk, "content": MARKS["note"], "note_type": MARKS["name"]})  # a 400
        self.post("companies-contact-create", {"company_id": self.company.pk, "full_name": MARKS["name"], "email": MARKS["phone"]})  # a 400

    def test_no_log_line_and_no_activity_row_holds_what_people_typed(self) -> None:
        with self.assertLogs(level=logging.DEBUG) as logged:
            self.run_everything()
        self.assertTrue(Action.objects.filter(origin="ACCEPTED_SUGGESTION").exists())  # the flow really ran to the end
        refused = [(route, status) for route, status, _ in self.writes if status not in (200, 201)]
        self.assertEqual(refused, [("notes-actions/note/create/", 400), ("companies/contact/create/", 400)])  # only the two bad requests
        self.assertGreater(ActivityLog.objects.count(), 10)
        text = "\n".join(logged.output)
        stored = "\n".join(str(entry.details) + entry.end_point for entry in ActivityLog.objects.all())
        for kind, mark in MARKS.items():
            with self.subTest(kind=kind):
                self.assertNotIn(mark, text)
                self.assertNotIn(mark, stored)
        for fragment in ("Priya", "Privatename", "priya.private", "7700", "mark-"):
            with self.subTest(fragment=fragment):
                self.assertNotIn(fragment, text)
                self.assertNotIn(fragment, stored)


    def test_every_write_endpoint_leaves_an_activity_row(self) -> None:
        self.run_everything()
        write_routes = {path for path, (_, verbs) in ROUTES.items() if verbs[0] != "get" and not path.startswith("auth/")}
        succeeded = {route for route, status, rows in self.writes if status in (200, 201)}
        self.assertEqual(write_routes - succeeded, set(), "the sweep must reach every write endpoint")
        for route, status, rows in self.writes:
            if status in (200, 201):
                with self.subTest(route=route):
                    self.assertGreaterEqual(rows, 1)
