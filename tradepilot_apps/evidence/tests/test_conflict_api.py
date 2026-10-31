from django.urls import reverse

from tradepilot_apps.activity_log.models import ActivityLog
from tradepilot_apps.companies.models import Company
from tradepilot_apps.evidence.models import ConflictSet, EvidenceClaim
from tradepilot_apps.evidence.tests.api_base import EvidenceApiTestCase

CONFLICT_LOGGER = "tradepilot_apps.evidence.views.conflict"
SECRET_NOTE = "Chose the registry because the director confirmed it by phone"


class ConflictApiTestCase(EvidenceApiTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.first, self.second = self.conflict()
        self.conflict_set = ConflictSet.objects.get()

    def resolve(self, **fields):
        payload = {"conflict_id": self.conflict_set.pk, "claim_id": self.first.pk, "note": "The registry is right", **fields}
        return self.put("evidence-conflict-resolve", {k: v for k, v in payload.items() if v is not None})

    def profile_field(self) -> dict:
        data = self.get("evidence-profile-get", company_id=self.company.pk).json()["data"]
        return {f["fieldKey"]: f for m in data["modules"] for f in m["fields"]}["company.status"]


class ListConflictsApiTests(ConflictApiTestCase):
    def test_it_needs_a_signed_in_user_and_is_not_writable(self) -> None:
        self.sign_out()
        self.assertEqual(self.client.get(reverse("evidence-conflict-get-all")).status_code, 401)
        self.sign_in()
        self.assertEqual(self.client.post(reverse("evidence-conflict-get-all"), {}, format="json").status_code, 405)

    def test_an_open_conflict_lists_its_field_and_claim_count(self) -> None:
        response = self.get("evidence-conflict-get-all", company_id=self.company.pk)
        self.assertEqual(response.status_code, 200, response.content)
        row = response.json()["data"]["data"][0]
        self.assertEqual((row["conflictId"], row["companyId"], row["fieldKey"], row["fieldLabel"], row["status"], row["claimCount"]),
                         (self.conflict_set.pk, self.company.pk, "company.status", "Status", "OPEN", 2))
        self.assertEqual((row["selectedClaimId"], row["resolvedById"], row["resolvedAt"], row["resolutionNote"]), (None, None, None, ""))
        self.assertEqual(response.json()["data"]["totalCount"], 1)

    def test_filters_and_blank_filters(self) -> None:
        other = Company.create("Other Co", self.admin.pk)
        for params, expected in (({"status": "OPEN"}, 1), ({"status": "RESOLVED"}, 0), ({"field_key": "company.status"}, 1),
                                 ({"field_key": "company.business_model"}, 0), ({"company_id": other.pk}, 0),
                                 ({"status": "", "company_id": "", "field_key": ""}, 1)):
            with self.subTest(params=params):
                self.assertEqual(self.get("evidence-conflict-get-all", **params).json()["data"]["totalCount"], expected)
        for params in ({"status": "DONE"}, {"company_id": "x"}):
            self.assertEqual(self.get("evidence-conflict-get-all", **params).status_code, 400)

    def test_a_decided_conflict_shows_who_decided_and_why(self) -> None:
        ConflictSet.resolve(self.conflict_set.pk, self.first.pk, self.manager, "Registry wins")
        row = self.get("evidence-conflict-get-all", status="RESOLVED").json()["data"]["data"][0]
        self.assertEqual((row["selectedClaimId"], row["resolvedById"], row["resolutionNote"]), (self.first.pk, self.manager.pk, "Registry wins"))
        self.assertIsNotNone(row["resolvedAt"])

    def test_a_missing_company_is_a_404_and_a_deactivated_companys_conflicts_never_appear(self) -> None:
        self.assertEqual(self.get("evidence-conflict-get-all", company_id=999999).status_code, 404)
        Company.remove(self.company.pk)
        self.assertEqual(self.get("evidence-conflict-get-all").json()["data"]["totalCount"], 0)

    def test_sort_and_values(self) -> None:
        self.assertEqual(self.get("evidence-conflict-get-all", values="conflictId,status").json()["data"]["data"],
                         [{"conflictId": self.conflict_set.pk, "status": "OPEN"}])
        self.assertEqual(self.get("evidence-conflict-get-all", sort_by="createdAt", sort_order="desc").status_code, 200)
        for params in ({"sort_by": "claimCount"}, {"sort_by": "nope"}, {"values": "password"}, {"filter_key": "password", "filter_value": "x"}):
            with self.subTest(params=params):
                self.assertEqual(self.get("evidence-conflict-get-all", **params).status_code, 400)


class ResolveConflictApiTests(ConflictApiTestCase):
    def test_a_manager_chooses_a_claim_and_the_profile_follows(self) -> None:
        self.sign_in_as("manager@example.com")
        with self.assertLogs(CONFLICT_LOGGER, level="INFO"):
            response = self.resolve(note=SECRET_NOTE)
        self.assertEqual(response.status_code, 200, response.content)
        data = response.json()["data"]
        self.assertEqual((response.json()["message"], data["status"], data["selectedClaimId"], data["resolvedById"], data["resolutionNote"]),
                         ("Conflict decided", "RESOLVED", self.first.pk, self.manager.pk, SECRET_NOTE))
        self.assertEqual(data["claimCount"], 2)
        field = self.profile_field()
        self.assertEqual((field["value"], field["hasConflict"], field["verificationStatus"]), ("Retailer", False, "UNVERIFIED"))

    def test_every_competing_claim_stays_visible_afterwards(self) -> None:
        self.sign_in_as("admin@example.com")
        self.resolve()
        listed = self.get("evidence-claim-get-all", conflict_set_id=self.conflict_set.pk)
        self.assertEqual(listed.json()["data"]["totalCount"], 2)
        self.assertEqual(EvidenceClaim.objects.filter(conflict_set=self.conflict_set).count(), 2)

    def test_an_admin_can_accept_the_disagreement_as_unresolved(self) -> None:
        self.sign_in_as("admin@example.com")
        response = self.resolve(claim_id=None, accept_as_unresolved=True, note="Need a call with the buyer")
        self.assertEqual(response.status_code, 200, response.content)
        data = response.json()["data"]
        self.assertEqual((data["status"], data["selectedClaimId"], data["resolvedById"]), ("ACCEPTED_AS_UNRESOLVED", None, self.admin.pk))
        self.assertEqual(self.profile_field()["verificationStatus"], "CONFLICTING")

    def test_a_sales_user_cannot_decide_and_nothing_changes(self) -> None:
        response = self.resolve()
        self.assertEqual(response.status_code, 403, response.content)
        self.conflict_set.refresh_from_db()
        self.assertEqual((self.conflict_set.status, self.conflict_set.selected_claim_id), ("OPEN", None))
        self.assertEqual(self.profile_field()["verificationStatus"], "CONFLICTING")

    def test_a_sales_user_is_refused_before_the_request_is_even_looked_at(self) -> None:
        for payload in ({}, {"conflict_id": "x"}, {"conflict_id": 999999, "note": "n", "claim_id": 1}):
            with self.subTest(payload=payload):
                self.assertEqual(self.put("evidence-conflict-resolve", payload).status_code, 403)

    def test_it_needs_a_signed_in_user(self) -> None:
        self.sign_out()
        self.assertEqual(self.resolve().status_code, 401)

    def test_a_claim_or_an_acceptance_is_needed_but_not_both(self) -> None:
        self.sign_in_as("manager@example.com")
        for fields in ({"claim_id": None}, {"accept_as_unresolved": True}):
            with self.subTest(fields=fields):
                response = self.resolve(**fields)
                self.assertEqual(response.status_code, 400, response.content)
                self.assertIn("not both and not neither", self.errors(response))
        self.conflict_set.refresh_from_db()
        self.assertEqual(self.conflict_set.status, "OPEN")

    def test_a_note_is_always_required(self) -> None:
        self.sign_in_as("manager@example.com")
        for note in (None, "", "   "):
            with self.subTest(note=note):
                response = self.resolve(note=note) if note is not None else self.put(
                    "evidence-conflict-resolve", {"conflict_id": self.conflict_set.pk, "claim_id": self.first.pk})
                self.assertEqual(response.status_code, 400, response.content)
                self.assertIn("note", self.errors(response))
        self.assertEqual(self.resolve(note="x" * 5001).status_code, 400)

    def test_ids_must_be_positive_numbers(self) -> None:
        self.sign_in_as("manager@example.com")
        for fields in ({"conflict_id": 0}, {"conflict_id": "x"}, {"claim_id": 0}, {"claim_id": "x"}):
            with self.subTest(fields=fields):
                self.assertEqual(self.resolve(**fields).status_code, 400)

    def test_the_chosen_claim_must_belong_to_the_conflict(self) -> None:
        self.sign_in_as("manager@example.com")
        stray = self.research(self.model_field, "Retailer")
        response = self.resolve(claim_id=stray.pk)
        self.assertEqual(response.status_code, 409, response.content)
        self.assertEqual(self.resolve(claim_id=999999).status_code, 409)
        self.conflict_set.refresh_from_db()
        self.assertEqual(self.conflict_set.status, "OPEN")

    def test_a_decided_conflict_cannot_be_decided_again(self) -> None:
        self.sign_in_as("manager@example.com")
        self.assertEqual(self.resolve().status_code, 200)
        again = self.resolve(claim_id=self.second.pk, note="Changed my mind")
        self.assertEqual(again.status_code, 409, again.content)
        self.conflict_set.refresh_from_db()
        self.assertEqual(self.conflict_set.selected_claim_id, self.first.pk)

    def test_unknown_conflicts_and_those_of_deactivated_companies_are_a_404(self) -> None:
        self.sign_in_as("manager@example.com")
        self.assertEqual(self.resolve(conflict_id=999999).status_code, 404)
        Company.remove(self.company.pk)
        self.assertEqual(self.resolve().status_code, 404)

    def test_the_note_is_never_logged(self) -> None:
        self.sign_in_as("manager@example.com")
        with self.assertLogs(CONFLICT_LOGGER, level="INFO") as logs:
            self.resolve(note=SECRET_NOTE)
        text = " ".join(logs.output)
        self.assertIn(f"conflict_id={self.conflict_set.pk}", text)
        self.assertNotIn("registry", text.lower())

    def test_the_activity_log_records_who_decided_but_not_the_note(self) -> None:
        self.sign_in_as("manager@example.com")
        self.resolve(note=SECRET_NOTE)
        entry = ActivityLog.objects.filter(model="ConflictSet", action="Update").first()
        self.assertEqual((entry.user_id, entry.method), (self.manager.pk, "PUT"))
        self.assertIn("status", entry.details["fields"])
        self.assertNotIn("director", str(entry.details))

    def test_it_is_not_reachable_with_other_verbs(self) -> None:
        self.sign_in_as("manager@example.com")
        for method in ("get", "post", "delete"):
            self.assertEqual(getattr(self.client, method)(reverse("evidence-conflict-resolve")).status_code, 405)
