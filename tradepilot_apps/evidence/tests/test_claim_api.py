from datetime import timedelta

from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from tradepilot_apps.common.models import SourceType
from tradepilot_apps.companies.models import Company
from tradepilot_apps.evidence.tests.api_base import EvidenceApiTestCase
from tradepilot_apps.evidence.tests.factories import make_source
from tradepilot_apps.notes_actions.models import Note

ENDPOINTS = ["evidence-claim-get", "evidence-claim-get-all"]
NOTE_BODY = "Internal: the buyer said the owner is difficult"
EVIDENCE_FIELDS = {
    "claimId", "companyId", "fieldDefinitionId", "fieldKey", "fieldLabel", "value", "sourceType", "sourceId", "sourceTitle",
    "sourceUrl", "sourcePublisher", "sourceProvider", "sourceDate", "retrievedAt", "complianceStatus", "supportingEvidence",
    "evidenceScope", "confidence", "lastVerifiedAt", "verificationStatus", "conflictSetId", "supersededById", "isAiGenerated",
    "extractedBy", "enteredById", "researchRunId", "intakeId", "createdAt",
}


class ClaimApiTestCase(EvidenceApiTestCase):
    def ids(self, response) -> list[int]:
        return [row["claimId"] for row in response.json()["data"]["data"]]


class ClaimAccessTests(ClaimApiTestCase):
    def test_every_endpoint_needs_a_signed_in_user(self) -> None:
        self.sign_out()
        for name in ENDPOINTS:
            with self.subTest(endpoint=name):
                self.assertEqual(self.client.get(reverse(name)).status_code, 401)

    def test_claims_cannot_be_written_over_http(self) -> None:
        claim = self.research(self.status_field, "Active")
        for name in ENDPOINTS:
            for method in ("post", "put", "patch", "delete"):
                with self.subTest(endpoint=name, method=method):
                    self.assertEqual(getattr(self.client, method)(reverse(name), {"claim_id": claim.pk}, format="json").status_code, 405)


class GetClaimApiTests(ClaimApiTestCase):
    def test_a_claim_is_the_evidence_object(self) -> None:
        source = make_source(SourceType.GOVERNMENT_REGISTRY, title="Companies House entry", url="https://registry.example/123",
                             publisher="Registry", source_date="2026-03-01")
        claim = self.research(self.status_field, "Active", source=source, confidence=88, supporting_evidence="Status: active",
                              evidence_scope="ONLINE_LISTING")
        response = self.get("evidence-claim-get", claim_id=claim.pk)
        self.assertEqual(response.status_code, 200, response.content)
        data = response.json()["data"]
        self.assertEqual((data["fieldKey"], data["fieldLabel"], data["value"]), ("company.status", "Status", "Active"))
        self.assertEqual((data["sourceType"], data["sourceTitle"], data["sourceUrl"], data["sourcePublisher"], data["sourceDate"]),
                         ("GOVERNMENT_REGISTRY", "Companies House entry", "https://registry.example/123", "Registry", "2026-03-01"))
        self.assertEqual((data["supportingEvidence"], data["confidence"], data["verificationStatus"], data["evidenceScope"]),
                         ("Status: active", 88, "UNVERIFIED", "ONLINE_LISTING"))
        self.assertEqual((data["complianceStatus"], data["isAiGenerated"], data["supersededById"], data["conflictSetId"]),
                         ("REVIEW_REQUIRED", False, None, None))
        self.assertIsNotNone(data["retrievedAt"])
        self.assertIsNotNone(data["createdAt"])

    def test_a_persons_entry_has_no_source(self) -> None:
        self.person_sets(self.stage, "Qualified")
        claim_id = self.ids(self.get("evidence-claim-get-all", company_id=self.company.pk))[0]
        data = self.get("evidence-claim-get", claim_id=claim_id).json()["data"]
        self.assertEqual((data["sourceType"], data["sourceId"], data["sourceTitle"], data["enteredById"]), ("USER_ENTRY", None, None, self.user.pk))
        self.assertEqual(data["verificationStatus"], "USER_PROVIDED")

    def test_values_selects_fields_and_refuses_unknown_names(self) -> None:
        claim = self.research(self.status_field, "Active")
        self.assertEqual(self.get("evidence-claim-get", claim_id=claim.pk, values="claimId,value").json()["data"],
                         {"claimId": claim.pk, "value": "Active"})
        for values in ("password", "claim_id", "intake"):
            with self.subTest(values=values):
                self.assertEqual(self.get("evidence-claim-get", claim_id=claim.pk, values=values).status_code, 400)

    def test_missing_claims_and_claims_of_deactivated_companies_are_a_404(self) -> None:
        other = Company.create("Other Co", self.admin.pk)
        claim = self.research(self.status_field, "Active", company=other)
        Company.remove(other.pk)
        for claim_id in (999999, claim.pk):
            with self.subTest(claim_id=claim_id):
                self.assertEqual(self.get("evidence-claim-get", claim_id=claim_id).status_code, 404)

    def test_the_id_is_required(self) -> None:
        for params in ({}, {"claim_id": "x"}, {"claim_id": 0}):
            with self.subTest(params=params):
                self.assertEqual(self.get("evidence-claim-get", **params).status_code, 400)


class ListClaimsApiTests(ClaimApiTestCase):
    def test_claims_come_back_oldest_first_with_paging(self) -> None:
        claims = [self.research(self.status_field, f"v{n}", source_type=SourceType.OFFICIAL_COMPANY) for n in range(1)]
        claims += [self.research(self.model_field, f"m{n}", source=make_source(SourceType.NEWS_PRESS)) for n in range(4)]
        first = self.get("evidence-claim-get-all", company_id=self.company.pk, limit=2)
        data = first.json()["data"]
        self.assertEqual(self.ids(first), [claims[0].pk, claims[1].pk])
        self.assertEqual((data["presentPage"], data["totalPage"], data["totalCount"]), (1, 3, 5))
        self.assertEqual(self.ids(self.get("evidence-claim-get-all", company_id=self.company.pk, limit=2, page_num=3)), [claims[4].pk])
        self.assertEqual(self.get("evidence-claim-get-all", limit=2, page_num=4).status_code, 400)

    def test_named_filters_combine_and_blank_ones_are_ignored(self) -> None:
        a = self.research(self.status_field, "Active", source_type=SourceType.OFFICIAL_COMPANY)
        b = self.research(self.model_field, "Retailer", source_type=SourceType.GOVERNMENT_REGISTRY, status="INFERRED")
        cases = [({"field_key": "company.status"}, [a.pk]), ({"verification_status": "INFERRED"}, [b.pk]),
                 ({"source_type": "GOVERNMENT_REGISTRY"}, [b.pk]), ({"field_key": "company.status", "verification_status": "INFERRED"}, []),
                 ({"field_key": "", "verification_status": "", "source_type": "", "conflict_set_id": "", "company_id": ""}, [a.pk, b.pk])]
        for params, expected in cases:
            with self.subTest(params=params):
                self.assertEqual(self.ids(self.get("evidence-claim-get-all", **params)), expected)

    def test_the_company_filter_keeps_other_active_companies_out(self) -> None:
        other = Company.create("Other Co", self.admin.pk)
        mine = self.research(self.status_field, "Mine")
        theirs = self.research(self.status_field, "Theirs", company=other)
        self.assertEqual(self.ids(self.get("evidence-claim-get-all", company_id=self.company.pk)), [mine.pk])
        self.assertEqual(self.ids(self.get("evidence-claim-get-all", company_id=other.pk)), [theirs.pk])
        self.assertEqual(sorted(self.ids(self.get("evidence-claim-get-all"))), sorted([mine.pk, theirs.pk]))

    def test_a_claim_shows_exactly_the_evidence_fields_and_never_the_raw_intake(self) -> None:
        from tradepilot_apps.intake.models import IntakeRecord

        record = IntakeRecord.objects.create(input_type="SALES_NOTES", submitted_by=self.user,
                                             raw_text="Call Jane Private on 555-0100", extracted={"phone": "555-0100"})
        claim = self.research(self.status_field, "Active", intake=record)
        response = self.get("evidence-claim-get", claim_id=claim.pk)
        data = response.json()["data"]
        self.assertEqual(data["intakeId"], record.pk)
        self.assertEqual(set(data), EVIDENCE_FIELDS)
        listed = self.get("evidence-claim-get-all", company_id=self.company.pk)
        self.assertEqual(set(listed.json()["data"]["data"][0]), EVIDENCE_FIELDS)
        for text in (response.content.decode(), listed.content.decode()):
            self.assertNotIn("Jane Private", text)
            self.assertNotIn("555-0100", text)

    def test_a_conflicts_claims_can_be_listed_by_the_conflict(self) -> None:
        first, second = self.conflict()
        self.research(self.model_field, "unrelated")
        first.refresh_from_db()
        listed = self.get("evidence-claim-get-all", conflict_set_id=first.conflict_set_id)
        self.assertEqual(self.ids(listed), [first.pk, second.pk])

    def test_superseded_claims_stay_visible_unless_current_only(self) -> None:
        self.person_sets(self.stage, "Lead")
        self.person_sets(self.stage, "Qualified")
        everything = self.get("evidence-claim-get-all", company_id=self.company.pk).json()["data"]["data"]
        self.assertEqual(sorted(row["supersededById"] is None for row in everything), [False, True])
        current = self.get("evidence-claim-get-all", company_id=self.company.pk, current_only="true").json()["data"]["data"]
        self.assertEqual([row["value"] for row in current], ["Qualified"])

    def test_search_looks_in_the_supporting_evidence(self) -> None:
        a = self.research(self.status_field, "Active", supporting_evidence="Listed as ACTIVE on the registry")
        self.research(self.model_field, "Retailer", supporting_evidence="Sells to shops")
        self.assertEqual(self.ids(self.get("evidence-claim-get-all", search_key="active")), [a.pk])

    def test_sort_and_filter_use_response_field_names(self) -> None:
        a = self.research(self.status_field, "A", confidence=10)
        b = self.research(self.model_field, "B", confidence=90, source=make_source(SourceType.NEWS_PRESS))
        self.assertEqual(self.ids(self.get("evidence-claim-get-all", sort_by="confidence", sort_order="desc")), [b.pk, a.pk])
        self.assertEqual(self.ids(self.get("evidence-claim-get-all", filter_key="sourceType", filter_value="NEWS_PRESS")), [b.pk])
        self.assertEqual(self.ids(self.get("evidence-claim-get-all", filter_key="fieldKey", filter_value="company.status")), [a.pk])
        for params in ({"sort_by": "nope"}, {"filter_key": "password", "filter_value": "x"}, {"filter_key": "sourceTitle", "filter_value": "x"},
                       {"filter_key": "supersededById", "filter_value": "1"}):
            with self.subTest(params=params):
                self.assertEqual(self.get("evidence-claim-get-all", **params).status_code, 400)

    def test_bad_filter_values_are_refused(self) -> None:
        for params in ({"verification_status": "CONFLICTING_ISH"}, {"source_type": "BLOG"}, {"company_id": "x"}, {"conflict_set_id": 0}):
            with self.subTest(params=params):
                self.assertEqual(self.get("evidence-claim-get-all", **params).status_code, 400)

    def test_dates_bound_the_list(self) -> None:
        self.research(self.status_field, "Active")
        yesterday = (timezone.now() - timedelta(days=1)).strftime("%d-%m-%y")
        self.assertEqual(self.get("evidence-claim-get-all", from_date=timezone.now().strftime("%d-%m-%y")).json()["data"]["totalCount"], 1)
        self.assertEqual(self.get("evidence-claim-get-all", to_date=yesterday).json()["data"]["totalCount"], 0)

    def test_a_missing_company_is_a_404_and_a_deactivated_companys_claims_never_appear(self) -> None:
        other = Company.create("Other Co", self.admin.pk)
        self.research(self.status_field, "Hidden", company=other)
        kept = self.research(self.status_field, "Kept")
        Company.remove(other.pk)
        self.assertEqual(self.get("evidence-claim-get-all", company_id=other.pk).status_code, 404)
        self.assertEqual(self.ids(self.get("evidence-claim-get-all")), [kept.pk])

    def test_internal_notes_never_appear_in_evidence(self) -> None:
        Note.create(self.company.pk, NOTE_BODY, self.user.pk)
        self.research(self.status_field, "Active")
        for name, params in (("evidence-claim-get-all", {}), ("evidence-profile-get", {"company_id": self.company.pk}),
                             ("evidence-conflict-get-all", {})):
            with self.subTest(endpoint=name):
                self.assertNotIn("buyer said", self.get(name, **params).content.decode())

    def test_the_number_of_queries_does_not_grow_with_the_rows(self) -> None:
        self.research(self.status_field, "one")
        with CaptureQueriesContext(connection) as small:
            self.get("evidence-claim-get-all")
        for number in range(15):
            self.research(self.model_field, f"value {number}", source=make_source(SourceType.NEWS_PRESS))
        with CaptureQueriesContext(connection) as large:
            self.get("evidence-claim-get-all", limit=50)
        self.assertEqual(len(small), len(large))


class RestrictedEvidenceTests(ClaimApiTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.open_claim = self.research(self.status_field, "Active")
        self.hidden_claim = self.research(self.model_field, "Secret", source=self.restricted_source())

    def test_restricted_claims_are_absent_by_default(self) -> None:
        listed = self.get("evidence-claim-get-all", company_id=self.company.pk)
        self.assertEqual(self.ids(listed), [self.open_claim.pk])
        self.assertNotIn("Secret", listed.content.decode())
        self.assertEqual(self.get("evidence-claim-get", claim_id=self.hidden_claim.pk).status_code, 404)

    def test_restricted_claims_are_absent_from_filtered_lists_and_search_too(self) -> None:
        for params in ({"field_key": "company.business_model"}, {"verification_status": "UNVERIFIED"}, {"conflict_set_id": 1}):
            with self.subTest(params=params):
                self.assertNotIn(self.hidden_claim.pk, self.ids(self.get("evidence-claim-get-all", **params)))

    def test_a_manager_or_admin_can_ask_for_them(self) -> None:
        for email in ("manager@example.com", "admin@example.com"):
            with self.subTest(email=email):
                self.sign_in_as(email)
                listed = self.get("evidence-claim-get-all", company_id=self.company.pk, include_restricted="true")
                self.assertEqual(self.ids(listed), [self.open_claim.pk, self.hidden_claim.pk])
                row = [r for r in listed.json()["data"]["data"] if r["claimId"] == self.hidden_claim.pk][0]
                self.assertEqual(row["complianceStatus"], "RESTRICTED")
                self.assertEqual(self.get("evidence-claim-get", claim_id=self.hidden_claim.pk, include_restricted="true").status_code, 200)

    def test_a_sales_user_cannot_ask_for_them(self) -> None:
        self.assertEqual(self.get("evidence-claim-get-all", include_restricted="true").status_code, 403)
        self.assertEqual(self.get("evidence-claim-get", claim_id=self.hidden_claim.pk, include_restricted="true").status_code, 403)
        self.assertEqual(self.get("evidence-claim-get-all", include_restricted="false").status_code, 200)

    def test_a_claim_without_a_source_is_never_treated_as_restricted(self) -> None:
        self.person_sets(self.stage, "Qualified")
        values = [row["value"] for row in self.get("evidence-claim-get-all", company_id=self.company.pk).json()["data"]["data"]]
        self.assertIn("Qualified", values)
