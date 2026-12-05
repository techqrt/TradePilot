from django.urls import reverse
from rest_framework.test import APIClient

from tradepilot.config import configurations
from tradepilot_apps.accounts.tests.base import PASSWORD
from tradepilot_apps.accounts.models import User, UserRole
from tradepilot_apps.common.models import ComplianceStatus, SourceType
from tradepilot_apps.companies.models import (
    Company, CompanyAlias, CompanyLegalEntity, CompanyRelationship, LegalEntity, LegalEntityRegistryPage, LinkType,
)
from tradepilot_apps.evidence.models import EvidenceClaim, Source
from tradepilot_apps.evidence.tests.factories import make_claim, make_definition, make_source
from tradepilot_apps.intake.models import ImportBatch, InputType, IntakeRecord
from tradepilot_apps.research.agents import legal_entity as agent
from tradepilot_apps.research.models import GapReason, GapStatus, ProviderCallLog, ResearchGap
from tradepilot_apps.research.providers import gleif
from tradepilot_apps.research.services import gleif_details as details
from tradepilot_apps.research.tests.test_gleif import LEI_A, LEI_B, GleifTestCase, item


class ResolutionTestCase(GleifTestCase):
    """GLEIF mocked; signed in as `owner`, the company's creator."""

    def setUp(self) -> None:
        super().setUp()
        self.user = User.objects.create_user("res.owner@example.com", PASSWORD, name="Owner")  # a SALES user who made the company
        Company.objects.filter(pk=self.company.pk).update(created_by=self.user)
        self.company.refresh_from_db()
        self.manager = User.objects.create_user("res.manager@example.com", PASSWORD, name="Manager", role=UserRole.MANAGER)
        self.stranger = User.objects.create_user("res.stranger@example.com", PASSWORD, name="Stranger")
        self.client = APIClient()
        self.sign_in_as(self.user.email)

    def sign_in_as(self, email: str) -> None:
        self.client.force_authenticate(User.objects.get(email=email))

    def get(self, name: str, **params):
        return self.client.get(reverse(name), params)

    def put(self, name: str, payload: dict):
        return self.client.put(reverse(name), payload, format="json")

    def entity(self, lei=LEI_A, name="Acme Widgets Inc", link_type=LinkType.CANDIDATE, company=None, **fields) -> LegalEntity:
        entity = LegalEntity.objects.create(lei=lei, legal_name=name, jurisdiction="US", **fields)
        CompanyLegalEntity.objects.create(company=company or self.company, legal_entity=entity, link_type=link_type)
        return entity

    def record(self, entity, **kwargs) -> None:
        LegalEntityRegistryPage.objects.create(
            legal_entity=entity, dataset=details.RECORD, page_number=1, source_url="https://gleif.example/r",
            payload={"data": item(entity.lei, entity.legal_name, **kwargs)})

    def link(self, entity) -> CompanyLegalEntity:
        return CompanyLegalEntity.objects.get(company=self.company, legal_entity=entity)

    def confirm(self, entity, **extra):
        return self.put("companies-legal-entity-confirm", {"company_id": self.company.pk, "legal_entity_id": entity.pk, **extra})

    def reject(self, entity, **extra):
        return self.put("companies-legal-entity-reject", {"company_id": self.company.pk, "legal_entity_id": entity.pk, **extra})

    def lookup(self):
        return self.put("companies-legal-entity-lookup", {"company_id": self.company.pk})

    def shown(self):
        response = self.get("companies-legal-entity-get", company_id=self.company.pk)
        self.assertEqual(response.status_code, 200, response.content)
        return {row["legalEntityId"]: row for row in response.json()["data"]["legalEntities"]}

    def identity(self):
        self.company.refresh_from_db()
        return self.company.identity_confidence, self.company.identity_resolved_at is not None


class ConfirmRejectTests(ResolutionTestCase):
    def test_confirming_makes_the_primary_link_and_resolves_the_identity(self) -> None:
        entity = self.entity()
        response = self.confirm(entity, note="  checked the registry  ")
        self.assertEqual(response.status_code, 200, response.content)
        link = self.link(entity)
        self.assertEqual((link.link_type, link.verification_status, link.decided_by_id, link.decision_note),
                         ("PRIMARY", "USER_PROVIDED", self.user.pk, "checked the registry"))
        self.assertIsNotNone(link.decided_at)
        self.assertEqual(self.identity(), (configurations.identity_confidence_threshold, True))
        [row] = response.json()["data"]["legalEntities"]
        self.assertEqual((row["linkType"], row["decidedById"], row["decidedByName"], row["decisionNote"]),
                         ("PRIMARY", self.user.pk, self.user.name, "checked the registry"))

    def test_a_higher_confidence_is_never_lowered(self) -> None:
        Company.record_identity(self.company.pk, 99)
        self.confirm(self.entity())
        self.assertEqual(self.identity(), (99, True))

    def test_confirming_another_entity_sends_the_first_back_to_candidate(self) -> None:
        first, second = self.entity(), self.entity(LEI_B, "Acme Widgets LLC")
        self.confirm(first, note="first")
        self.assertEqual(self.confirm(second).status_code, 200)
        old = self.link(first)
        self.assertEqual((old.link_type, old.verification_status, old.decided_by, old.decided_at, old.decision_note),
                         ("CANDIDATE", "UNVERIFIED", None, None, ""))
        self.assertEqual(self.link(second).link_type, "PRIMARY")

    def test_confirming_closes_only_the_companys_open_identity_gap(self) -> None:
        field = make_definition("identity.other", owner_type="RESEARCH")
        gap = ResearchGap.objects.create(company=self.company, reason=GapReason.BELOW_THRESHOLD, description="identity")
        other_field = ResearchGap.objects.create(company=self.company, field_definition=field, reason=GapReason.BELOW_THRESHOLD, description="f")
        other_reason = ResearchGap.objects.create(company=self.company, reason=GapReason.UNKNOWN, description="u")
        elsewhere = ResearchGap.objects.create(company=Company.create("Other", self.user.pk), reason=GapReason.BELOW_THRESHOLD, description="o")
        self.confirm(self.entity())
        statuses = [ResearchGap.objects.get(pk=row.pk).status for row in (gap, other_field, other_reason, elsewhere)]
        self.assertEqual(statuses, [GapStatus.RESOLVED, GapStatus.OPEN, GapStatus.OPEN, GapStatus.OPEN])

    def test_confirming_copies_nothing_into_the_profile(self) -> None:
        self.confirm(self.entity())
        self.assertFalse(EvidenceClaim.objects.filter(company=self.company).exists())

    def test_rejecting_the_confirmed_entity_clears_the_identity(self) -> None:
        entity = self.entity()
        self.confirm(entity)
        self.assertEqual(self.reject(entity, note="wrong country").status_code, 200)
        link = self.link(entity)
        self.assertEqual((link.link_type, link.verification_status, link.decided_by_id, link.decision_note),
                         ("REJECTED", "UNVERIFIED", self.user.pk, "wrong country"))
        self.assertEqual(self.identity(), (None, False))

    def test_rejecting_a_candidate_leaves_the_identity_alone(self) -> None:
        Company.record_identity(self.company.pk, 60)
        self.reject(self.entity())
        self.assertEqual(self.identity(), (60, False))

    def test_a_rejected_entity_may_be_confirmed_later(self) -> None:
        entity = self.entity()
        self.reject(entity)
        self.assertEqual(self.confirm(entity).status_code, 200)
        self.assertEqual(self.link(entity).link_type, "PRIMARY")

    def test_deciding_the_same_thing_twice_is_refused(self) -> None:
        entity, other = self.entity(), self.entity(LEI_B, "B")
        self.confirm(entity)
        self.reject(other)
        for response, text in ((self.confirm(entity), "already confirmed"), (self.reject(other), "already rejected")):
            self.assertEqual(response.status_code, 409, response.content)
            self.assertIn(text, response.content.decode())

    def test_an_entity_that_is_not_linked_to_the_company_is_not_found(self) -> None:
        other = self.entity(company=Company.create("Other", self.user.pk))
        self.assertEqual((self.confirm(other).status_code, self.reject(other).status_code), (404, 404))
        self.assertEqual(CompanyLegalEntity.objects.get().link_type, "CANDIDATE")

    def test_only_those_who_may_edit_the_company_decide(self) -> None:
        entity = self.entity()
        self.sign_in_as(self.stranger.email)
        self.assertEqual((self.confirm(entity).status_code, self.reject(entity).status_code, self.lookup().status_code), (403, 403, 403))
        self.assertEqual((self.link(entity).link_type, self.requests), ("CANDIDATE", []))
        self.sign_in_as(self.manager.email)
        self.assertEqual(self.confirm(entity).status_code, 200)
        Company.update(self.company.pk, {"owner_id": self.stranger.pk})
        self.sign_in_as(self.stranger.email)
        self.assertEqual(self.reject(entity).status_code, 200)

    def test_a_deleted_company_is_not_found_and_a_long_note_is_refused(self) -> None:
        entity = self.entity()
        self.assertEqual(self.confirm(entity, note="x" * 501).status_code, 400)
        Company.remove(self.company.pk)
        self.assertEqual((self.confirm(entity).status_code, self.reject(entity).status_code, self.lookup().status_code), (404, 404, 404))


class MatchReasonTests(ResolutionTestCase):
    def test_reasons_compare_names_country_and_status(self) -> None:
        good = self.entity(name="ACME WIDGETS INCORPORATED", entity_status="ACTIVE")
        self.record(good)
        bad = self.entity(LEI_B, "Other Holdings", entity_status="INACTIVE")
        self.record(bad, country="GB", status="INACTIVE")
        rows = self.shown()
        self.assertEqual(rows[good.pk]["matchReasons"],
                         {"nameMatches": True, "countryMatches": True, "entityActive": True, "registrationIssued": True})
        self.assertEqual(rows[bad.pk]["matchReasons"],
                         {"nameMatches": False, "countryMatches": False, "entityActive": False, "registrationIssued": True})

    def test_another_name_in_the_record_or_the_head_office_country_matches(self) -> None:
        entity = self.entity(name="Parent Holdings")
        self.record(entity, country="GB", hq="US", others=("Acme Widgets",))
        row = self.shown()[entity.pk]
        self.assertEqual((row["matchReasons"]["nameMatches"], row["matchReasons"]["countryMatches"], row["otherNames"]),
                         (True, True, ["Acme Widgets"]))

    def test_a_country_is_not_compared_without_a_registry_record(self) -> None:
        entity = self.entity()
        self.assertIsNone(self.shown()[entity.pk]["matchReasons"]["countryMatches"])

    def test_unknown_is_null_never_false(self) -> None:
        Company.update(self.company.pk, {"country_code": None})
        entity = self.entity()
        self.assertEqual(self.shown()[entity.pk]["matchReasons"],
                         {"nameMatches": True, "countryMatches": None, "entityActive": None, "registrationIssued": None})
        self.record(entity)  # the registry gives a country, but there is still none to compare it with
        self.assertIsNone(self.shown()[entity.pk]["matchReasons"]["countryMatches"])

    def test_restricted_claims_are_not_named(self) -> None:
        entity = self.entity()
        field = make_definition("identity.note", owner_type="RESEARCH", cardinality="MANY")
        claims = []
        for status in (ComplianceStatus.PUBLIC_SOURCE, ComplianceStatus.RESTRICTED):
            source = make_source(SourceType.REGISTRY_GLEIF, url=f"https://x.example/{status}", compliance_status=status)
            claims.append(make_claim(self.company, field, status, source=source, source_type=SourceType.REGISTRY_GLEIF))
        self.link(entity).evidence_claims.add(*claims)
        self.assertEqual(self.shown()[entity.pk]["evidenceClaimIds"], [claims[0].pk])


class LookupTests(ResolutionTestCase):
    def test_a_lookup_stores_candidates_and_fills_the_profile_under_the_research_rules(self) -> None:
        self.results = [item(LEI_A, "Acme Widgets Inc")]
        response = self.lookup()
        self.assertEqual(response.status_code, 200, response.content)
        [row] = response.json()["data"]["legalEntities"]
        self.assertEqual((row["lei"], row["linkType"]), (LEI_A, "CANDIDATE"))
        self.assertEqual(self.values(agent.F_LEI), [LEI_A])
        self.assertEqual(self.identity(), (None, False))
        calls = ProviderCallLog.objects.all()
        self.assertTrue(calls and all((call.run_id, call.cost_micros) == (None, 0) for call in calls))

    def test_nothing_found_is_an_empty_answer(self) -> None:
        response = self.lookup()
        self.assertEqual((response.status_code, response.json()["data"]["legalEntities"]), (200, []))

    def test_a_rejected_entity_is_not_proposed_again(self) -> None:
        self.results = [item(LEI_A, "Acme Widgets Inc")]
        self.lookup()
        entity = LegalEntity.objects.get(lei=LEI_A)
        self.reject(entity)
        self.lookup()
        self.assertEqual((self.link(entity).link_type, CompanyLegalEntity.objects.count()), ("REJECTED", 1))

    def test_switched_off_is_a_409(self) -> None:
        self.patch(gleif, "build_gleif_client", lambda: None)
        response = self.lookup()
        self.assertEqual(response.status_code, 409)
        self.assertIn("switched off", response.content.decode())

    def test_a_name_too_short_to_search_is_a_409(self) -> None:
        Company.update(self.company.pk, {"display_name": "AB"})
        response = self.lookup()
        self.assertEqual((response.status_code, self.requests), (409, []))
        self.assertIn("too short", response.content.decode())

    def test_gleif_trouble_is_a_503(self) -> None:
        self.status = 500
        self.assertEqual(self.lookup().status_code, 503)

    def test_a_full_limiter_is_a_503_without_a_call_or_a_gap(self) -> None:
        self.patch(self.guard, "seconds_to_wait", lambda: 30)
        self.assertEqual((self.lookup().status_code, self.requests, ResearchGap.objects.count()), (503, [], 0))


class QueueTests(ResolutionTestCase):
    def rows(self, **params):
        response = self.get("companies-resolution-get-all", **params)
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()["data"]["data"]

    def setUp(self) -> None:
        super().setUp()
        self.entity()
        self.entity(LEI_B, "B", link_type=LinkType.REJECTED)
        self.bare = Company.create("Bare Co", self.user.pk, country_code="GB", owner_id=self.stranger.pk)
        self.done = Company.create("Done Co", self.user.pk)
        self.entity("E" * 20, "Done Legal", link_type=LinkType.PRIMARY, company=self.done)
        self.sure = Company.create("Sure Co", self.user.pk)
        Company.record_identity(self.sure.pk, configurations.identity_confidence_threshold)
        self.unsure = Company.create("Unsure Co", self.user.pk)
        Company.record_identity(self.unsure.pk, configurations.identity_confidence_threshold - 1)
        Company.remove(Company.create("Gone Co", self.user.pk).pk)

    def test_each_company_has_a_state(self) -> None:
        found = {row["displayName"]: (row["state"], row["candidateCount"]) for row in self.rows()}
        self.assertEqual(found, {"Acme Widgets, Inc.": ("NEEDS_REVIEW", 1), "Bare Co": ("NO_CANDIDATES", 0), "Done Co": ("RESOLVED", 0),
                                 "Example Co": ("NO_CANDIDATES", 0), "Sure Co": ("RESOLVED", 0), "Unsure Co": ("NO_CANDIDATES", 0)})
        done = next(row for row in self.rows() if row["displayName"] == "Done Co")
        self.assertEqual((done["confirmedLegalName"], done["confirmedLei"]), ("Done Legal", "E" * 20))

    def test_filters_and_search(self) -> None:
        names = lambda **params: [row["displayName"] for row in self.rows(**params)]
        self.assertEqual(names(state="NEEDS_REVIEW"), ["Acme Widgets, Inc."])
        self.assertEqual(names(country_code="gb"), ["Bare Co"])
        self.assertEqual(names(owner_id=self.stranger.pk), ["Bare Co"])
        self.assertEqual(names(search_key="done"), ["Done Co"])

    def test_sorting_puts_unknown_last(self) -> None:
        names = lambda order: [row["displayName"] for row in self.rows(sort_by="identityConfidence", sort_order=order)][:2]
        self.assertEqual((names("asc"), names("desc")), (["Unsure Co", "Sure Co"], ["Sure Co", "Unsure Co"]))
        self.assertEqual(self.rows(sort_by="candidateCount", sort_order="desc")[0]["displayName"], "Acme Widgets, Inc.")
        self.assertEqual(self.rows(sort_order="desc")[0]["displayName"], "Unsure Co")

    def test_pages_and_selected_values(self) -> None:
        response = self.get("companies-resolution-get-all", limit=2, page_num=2, values="displayName,state")
        data = response.json()["data"]
        self.assertEqual((data["totalCount"], [sorted(row) for row in data["data"]]), (6, [["displayName", "state"]] * 2))

    def test_bad_parameters_are_refused(self) -> None:
        for params in ({"state": "NOPE"}, {"sort_by": "ownerName"}, {"filter_key": "countryCode", "filter_value": "GB"}, {"country_code": "GBR"}):
            self.assertEqual(self.get("companies-resolution-get-all", **params).status_code, 400, params)

    def test_the_import_file_name_is_for_the_uploader_and_managers(self) -> None:
        batch = ImportBatch.objects.create(file_name="buyers.csv", row_count=1, created_by=self.stranger)
        IntakeRecord.objects.create(input_type=InputType.IMPORT_ROW, batch=batch, company=self.bare, extracted={"rowNumber": 7}, raw_text="row",
                                    submitted_by=self.stranger)
        row = lambda: next((r["importFileName"], r["importRowNumber"]) for r in self.rows() if r["displayName"] == "Bare Co")
        self.assertEqual(row(), (None, 7))
        self.sign_in_as(self.stranger.email)
        self.assertEqual(row(), ("buyers.csv", 7))
        self.sign_in_as(self.manager.email)
        self.assertEqual(row(), ("buyers.csv", 7))


class CompanyLinkTests(ResolutionTestCase):
    def claim(self, status):
        field = getattr(self, "field", None) or make_definition("identity.note", owner_type="RESEARCH", cardinality="MANY")
        self.field = field
        source = make_source(SourceType.REGISTRY_GLEIF, url=f"https://x.example/{Source.objects.count()}", compliance_status=status)
        return make_claim(self.company, field, "v", source=source, source_type=SourceType.REGISTRY_GLEIF)

    def listed(self, name, **params):
        response = self.get(name, company_id=self.company.pk, **params)
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()["data"]["data"]

    def test_aliases_are_listed_with_counted_evidence(self) -> None:
        bare = CompanyAlias.objects.create(company=self.company, alias_type="TRADE_NAME", value="Acme")
        mixed = CompanyAlias.objects.create(company=self.company, alias_type="BRAND", value="Widgetry")
        mixed.evidence_claims.add(self.claim("PUBLIC_SOURCE"), self.claim("RESTRICTED"))
        secret = CompanyAlias.objects.create(company=self.company, alias_type="BRAND", value="Hidden")
        secret.evidence_claims.add(self.claim("RESTRICTED"))
        CompanyAlias.objects.create(company=Company.create("Other", self.user.pk), alias_type="BRAND", value="Elsewhere")
        found = {row["aliasId"]: row["evidenceClaimCount"] for row in self.listed("companies-alias-get-all")}
        self.assertEqual(found, {bare.pk: 0, mixed.pk: 1})
        self.assertEqual([r["value"] for r in self.listed("companies-alias-get-all", search_key="widg")], ["Widgetry"])
        self.assertEqual([r["value"] for r in self.listed("companies-alias-get-all", filter_key="aliasType", filter_value="TRADE_NAME")], ["Acme"])

    def test_relationships_both_ways_with_a_direction(self) -> None:
        other = Company.create("Retailer", self.user.pk)
        gone = Company.create("Gone", self.user.pk)
        out = CompanyRelationship.objects.create(company=self.company, related_name="A Supplier", relationship_type="SUPPLIER")
        incoming = CompanyRelationship.objects.create(company=other, related_company=self.company, relationship_type="RETAIL_PARTNER")
        CompanyRelationship.objects.create(company=self.company, related_company=gone, relationship_type="SUPPLIER")
        CompanyRelationship.objects.create(company=gone, related_company=self.company, relationship_type="SUPPLIER")
        secret = CompanyRelationship.objects.create(company=self.company, related_name="Hidden", relationship_type="SUPPLIER")
        secret.evidence_claims.add(self.claim("RESTRICTED"))
        CompanyRelationship.objects.create(company=other, related_name="Unrelated", relationship_type="SUPPLIER")
        Company.remove(gone.pk)
        rows = {row["relationshipId"]: row for row in self.listed("companies-relationship-get-all")}
        self.assertEqual({pk: row["direction"] for pk, row in rows.items()}, {out.pk: "OUTGOING", incoming.pk: "INCOMING"})
        self.assertEqual((rows[incoming.pk]["companyName"], rows[incoming.pk]["relatedCompanyName"]), ("Retailer", self.company.display_name))
        self.assertEqual([r["relatedName"] for r in self.listed("companies-relationship-get-all", search_key="supp")], ["A Supplier"])
        only = self.listed("companies-relationship-get-all", values="relatedName")
        self.assertTrue(all(set(row) == {"relatedName"} for row in only), only)

    def test_computed_columns_cannot_be_sorted_or_filtered(self) -> None:
        for params in ({"sort_by": "direction"}, {"sort_by": "evidenceClaimCount"}, {"filter_key": "direction", "filter_value": "x"}):
            response = self.get("companies-relationship-get-all", company_id=self.company.pk, **params)
            self.assertEqual(response.status_code, 400, response.content)

    def test_a_deleted_company_has_no_lists(self) -> None:
        Company.remove(self.company.pk)
        for name in ("companies-alias-get-all", "companies-relationship-get-all"):
            self.assertEqual(self.get(name, company_id=self.company.pk).status_code, 404, name)
