import logging
from dataclasses import replace
from datetime import timedelta
from unittest import mock

import httpx
from django.utils import timezone

from tradepilot.config import configurations
from tradepilot_apps.common.models import AgentType, ProviderCode, QueryOutcome, SourceType
from tradepilot_apps.companies.models import Company, CompanyAlias, CompanyLegalEntity, LegalEntity, LegalEntityRegistryPage, LegalEntityRelationship
from tradepilot_apps.evidence.models import EvidenceClaim, ProfileField
from tradepilot_apps.evidence.tests.api_base import EvidenceApiTestCase
from tradepilot_apps.evidence.tests.factories import make_definition
from tradepilot_apps.research.agents import legal_entity as agent
from tradepilot_apps.research.models import GapReason, ProviderCallLog, ProviderConfig, ResearchGap, ResearchRun, ResearchStep
from tradepilot_apps.research.providers import gleif
from tradepilot_apps.research.services.gleif_details import GleifDetails
from tradepilot_apps.research.services.limits import LocalStore, ProviderGuard
from tradepilot_apps.research.tests.helpers import ResearchTestCase

BASE = "https://gleif.example/api/v1"
LEI_A, LEI_B, LEI_P, LEI_U = "A" * 18 + "11", "B" * 18 + "22", "C" * 18 + "33", "D" * 18 + "44"


def item(lei, name, country="US", status="ACTIVE", others=(), hq=None):
    return {"type": "lei-records", "id": lei, "attributes": {"lei": lei, "entity": {
        "legalName": {"name": name}, "otherNames": [{"name": o} for o in others],
        "legalAddress": {"addressLines": ["1 Main St"], "city": "Town", "postalCode": "1", "country": country},
        "headquartersAddress": {"country": hq or country}, "jurisdiction": country, "registeredAs": "123",
        "registeredAt": {"id": "RA000001"}, "legalForm": {"id": "ABCD"}, "status": status}, "registration": {"status": "ISSUED"}}}


class GleifTestCase(ResearchTestCase):
    def setUp(self) -> None:
        super().setUp()
        many = (agent.F_CANDIDATES, agent.F_OTHER_NAMES, agent.F_BIC, agent.F_SUBSIDIARIES)
        dates = (agent.F_CREATED, agent.F_LEI_RENEWAL)
        self.fields = {key: make_definition(key, owner_type="RESEARCH", cardinality="MANY" if key in many else "ONE",
                                            data_type="DATE" if key in dates else "TEXT")
                       for key in (*agent.FIELD_KEYS, *agent.DETAIL_KEYS)}
        self.company = Company.create("Acme Widgets, Inc.", self.user.pk, country_code="US")
        self.results, self.parents, self.requests = [], {}, []
        self.status = 200
        self.run_row = ResearchRun.objects.create(company=self.company, objective="o", max_source_queries=5, requested_by=self.user)
        self.step = ResearchStep.objects.create(run=self.run_row, agent_type=AgentType.IDENTITY, position=1)
        self.context = mock.Mock(run=self.run_row, step=self.step)
        client = gleif.GleifClient(BASE, transport=httpx.MockTransport(self.respond))
        self.patch(gleif, "build_gleif_client", lambda: client)
        self.guard = ProviderGuard(LocalStore(), 1000, prefix="test:gleif")
        self.patch(gleif, "default_gleif_guard", lambda: self.guard)

    def patch(self, module, name, value) -> None:
        patcher = mock.patch.object(module, name, value)
        patcher.start()
        self.addCleanup(patcher.stop)

    def respond(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.status != 200:
            return httpx.Response(self.status, json={})
        parts = request.url.path.rstrip("/").split("/")
        if parts[-1] == "lei-records":
            return httpx.Response(200, json={"data": self.results})
        found = self.parents.get((parts[-2], parts[-1]))
        return httpx.Response(200, json={"data": found}) if found else httpx.Response(404, json={"errors": []})

    def look(self) -> bool:
        return agent.lookup_legal_entity(self.context, self.company)

    def values(self, key):
        return list(EvidenceClaim.objects.filter(company=self.company, field_definition=self.fields[key], superseded_by__isnull=True)
                    .order_by("claim_id").values_list("value", flat=True))

    def gap(self, key):
        return ResearchGap.objects.filter(company=self.company, field_definition=self.fields[key], status="OPEN").values_list("reason", flat=True).first()


class OneMatchTests(GleifTestCase):
    def test_one_active_entity_in_the_known_country_fills_name_and_lei_as_unverified_registry_evidence(self) -> None:
        self.results = [item(LEI_A, "ACME WIDGETS INCORPORATED"), item(LEI_B, "Acme Widgets Holdings Ltd")]
        self.assertTrue(self.look())
        self.assertEqual((self.values(agent.F_LEI), self.values(agent.F_NAME)), ([LEI_A], ["ACME WIDGETS INCORPORATED"]))
        claim = EvidenceClaim.objects.get(company=self.company, field_definition=self.fields[agent.F_LEI])
        self.assertEqual((claim.source_type, claim.verification_status, claim.is_ai_generated, claim.extracted_by),
                         (SourceType.REGISTRY_GLEIF, "UNVERIFIED", False, "TradePilot GLEIF lookup"))
        self.assertEqual((claim.source.url, claim.source.provider), (f"{BASE}/lei-records/{LEI_A}", ProviderCode.GLEIF))
        entity = LegalEntity.objects.get()
        link = CompanyLegalEntity.objects.get()
        self.assertEqual((entity.lei, entity.registration_number, entity.entity_status, link.link_type, link.verification_status),
                         (LEI_A, "123", "ACTIVE", "CANDIDATE", "UNVERIFIED"))
        self.assertIn(claim, entity.evidence_claims.all())
        self.assertIn(claim, link.evidence_claims.all())
        self.company.refresh_from_db()
        self.assertIsNone(self.company.identity_confidence)

    def test_only_the_name_without_its_legal_form_is_sent(self) -> None:
        self.look()
        [request] = self.requests
        self.assertEqual(request.url.params["filter[entity.legalName]"], "acme widgets")
        self.assertNotIn("US", str(request.url))

    def test_every_call_is_logged_as_free_with_the_run(self) -> None:
        self.results = [item(LEI_A, "Acme Widgets Inc")]
        self.look()
        rows = ProviderCallLog.objects.order_by("pk")
        self.assertEqual([r.prompt_label for r in rows], ["gleif.search", "gleif.direct_parent", "gleif.ultimate_parent"])
        self.assertTrue(all((r.provider_code, r.cost_micros, r.run_id) == ("GLEIF", 0, self.run_row.pk) for r in rows))

    def test_parents_become_entities_relationships_and_claims(self) -> None:
        self.results = [item(LEI_A, "Acme Widgets Inc")]
        self.parents = {(LEI_A, "direct-parent"): item(LEI_P, "Acme Group", "GB"), (LEI_A, "ultimate-parent"): item(LEI_U, "Acme Global", "JP")}
        self.look()
        self.assertEqual(self.values(agent.F_DIRECT), [f"Acme Group (LEI {LEI_P})"])
        self.assertEqual(self.values(agent.F_ULTIMATE), [f"Acme Global (LEI {LEI_U})"])
        self.assertEqual(set(LegalEntityRelationship.objects.values_list("child__lei", "parent__lei", "relationship_type")),
                         {(LEI_A, LEI_P, "DIRECT_PARENT"), (LEI_A, LEI_U, "ULTIMATE_PARENT")})
        self.assertFalse(CompanyLegalEntity.objects.filter(legal_entity__lei=LEI_P).exists())
        claim = EvidenceClaim.objects.get(field_definition=self.fields[agent.F_DIRECT])
        self.assertEqual(claim.source.url, f"{BASE}/lei-records/{LEI_A}/direct-parent")
        self.assertIn(f"for LEI {LEI_A}", claim.supporting_evidence)

    def test_a_changed_parent_replaces_the_old_claim(self) -> None:
        self.results = [item(LEI_A, "Acme Widgets Inc")]
        self.parents = {(LEI_A, "direct-parent"): item(LEI_P, "Acme Group", "GB")}
        self.look()
        self.parents = {(LEI_A, "direct-parent"): item(LEI_U, "Acme Global", "JP")}
        self.look()
        self.assertEqual(self.values(agent.F_DIRECT), [f"Acme Global (LEI {LEI_U})"])

    def test_no_reported_parent_is_a_gap_not_a_value(self) -> None:
        self.results = [item(LEI_A, "Acme Widgets Inc")]
        self.look()
        self.assertEqual((self.values(agent.F_DIRECT), self.gap(agent.F_DIRECT), self.gap(agent.F_ULTIMATE)), ([], "UNKNOWN", "UNKNOWN"))

    def test_asking_again_adds_no_rows_and_no_conflict(self) -> None:
        self.results = [item(LEI_A, "Acme Widgets Inc")]
        self.look()
        self.look()
        self.assertEqual((LegalEntity.objects.count(), CompanyLegalEntity.objects.count(), len(self.values(agent.F_LEI))), (1, 1, 1))
        self.assertEqual(ProfileField.objects.get(company=self.company, field_definition=self.fields[agent.F_LEI]).value, LEI_A)

    def test_a_dotted_legal_form_is_one_word(self) -> None:
        for written, expected in (("Nestlé S.A.", "nestle"), ("Acme S.p.A.", "acme"), ("Acme B.V.", "acme"), ("J.P. Morgan Inc.", "jpmorgan")):
            with self.subTest(written=written):
                self.assertEqual(agent.legal_core(written), expected)

    def test_an_alias_and_a_former_name_of_the_record_both_match(self) -> None:
        CompanyAlias.objects.create(company=self.company, alias_type="LEGAL_NAME", value="Roadrunner Supplies LLC")
        self.results = [item(LEI_A, "Zeta Corp", others=("Roadrunner Supplies",))]
        self.look()
        self.assertEqual(self.values(agent.F_LEI), [LEI_A])


class CarefulMatchingTests(GleifTestCase):
    def assert_only_candidates(self, count: int, reason: str) -> None:
        self.assertEqual((self.values(agent.F_LEI), self.values(agent.F_NAME), len(self.values(agent.F_CANDIDATES))), ([], [], count))
        self.assertEqual(self.gap(agent.F_LEI), reason)
        self.assertEqual(len(self.requests), 1)  # no parent is asked for an unconfirmed entity

    def test_two_matches_are_ambiguous(self) -> None:
        self.results = [item(LEI_A, "Acme Widgets Inc"), item(LEI_B, "Acme Widgets LLC")]
        self.look()
        self.assert_only_candidates(2, GapReason.AMBIGUOUS)

    def test_an_unknown_country_never_confirms(self) -> None:
        Company.objects.filter(pk=self.company.pk).update(country_code=None)
        self.company.refresh_from_db()
        self.results = [item(LEI_A, "Acme Widgets Inc", "FR")]
        self.look()
        self.assert_only_candidates(1, GapReason.NEEDS_VERIFICATION)

    def test_an_inactive_entity_is_not_chosen(self) -> None:
        self.results = [item(LEI_A, "Acme Widgets Inc", status="INACTIVE")]
        self.look()
        self.assert_only_candidates(1, GapReason.NEEDS_VERIFICATION)

    def test_the_same_name_in_another_country_is_not_stored(self) -> None:
        self.results = [item(LEI_A, "Acme Widgets SA", "FR")]
        self.assertFalse(self.look())
        self.assertEqual((LegalEntity.objects.count(), self.gap(agent.F_LEI)), (0, "UNKNOWN"))

    def test_a_headquarters_in_the_known_country_counts(self) -> None:
        self.results = [item(LEI_A, "Acme Widgets Ltd", "KY", hq="US")]
        self.look()
        self.assertEqual(self.values(agent.F_LEI), [LEI_A])

    def test_a_longer_name_is_a_different_company(self) -> None:
        self.results = [item(LEI_A, "Acme Widgets Investments Inc")]
        self.assertFalse(self.look())
        self.assertEqual(LegalEntity.objects.count(), 0)

    def test_a_rejected_entity_is_left_alone(self) -> None:
        entity = LegalEntity.objects.create(lei=LEI_A, legal_name="Acme Widgets Inc", jurisdiction="US")
        CompanyLegalEntity.objects.create(company=self.company, legal_entity=entity, link_type="REJECTED")
        self.results = [item(LEI_A, "Acme Widgets Inc")]
        self.assertFalse(self.look())
        self.assertEqual((CompanyLegalEntity.objects.get().link_type, self.values(agent.F_CANDIDATES)), ("REJECTED", []))

    def test_a_persons_primary_entity_decides_between_two_matches(self) -> None:
        entity = LegalEntity.objects.create(lei=LEI_B, legal_name="Acme Widgets LLC", jurisdiction="US")
        CompanyLegalEntity.objects.create(company=self.company, legal_entity=entity, link_type="PRIMARY")
        self.results = [item(LEI_A, "Acme Widgets Inc"), item(LEI_B, "Acme Widgets LLC")]
        self.look()
        self.assertEqual(self.values(agent.F_LEI), [LEI_B])
        self.assertEqual(CompanyLegalEntity.objects.get(legal_entity=entity).link_type, "PRIMARY")

    def test_at_most_five_candidates_are_stored(self) -> None:
        self.results = [item(f"{letter * 18}11", "Acme Widgets Inc") for letter in "EFGHIJK"]
        self.look()
        self.assertEqual(LegalEntity.objects.count(), 5)


class TroubleTests(GleifTestCase):
    def test_a_gleif_failure_is_a_gap_and_never_an_error(self) -> None:
        for status in (429, 500, 400):
            with self.subTest(status=status):
                self.status = status
                self.assertFalse(self.look())
                self.assertEqual(self.gap(agent.F_LEI), "UNAVAILABLE")

    def test_the_limiter_sends_nothing_when_the_minute_is_full(self) -> None:
        self.guard = ProviderGuard(LocalStore(), 0, prefix="test:full")
        self.assertFalse(self.look())
        self.assertEqual((self.requests, ProviderCallLog.objects.count(), self.gap(agent.F_LEI)), ([], 0, "UNAVAILABLE"))

    def test_an_unexpected_error_is_logged_and_swallowed(self) -> None:
        with mock.patch.object(agent, "_lookup", side_effect=RuntimeError("boom")):
            with self.assertLogs(level=logging.ERROR):
                self.assertFalse(self.look())

    def test_bad_records_are_ignored(self) -> None:
        self.results = [{"attributes": {"lei": "short", "entity": {"legalName": {"name": "Acme Widgets"}}}}, "junk", {"attributes": None}]
        self.assertFalse(self.look())
        self.assertEqual(LegalEntity.objects.count(), 0)

    def test_a_record_with_a_malformed_lei_is_not_read(self) -> None:
        self.assertIsNone(gleif.parse_record(item("short", "Acme"), BASE))
        self.assertIsNone(gleif.parse_record(item("../../" + "A" * 14, "Acme"), BASE))
        self.assertIsNotNone(gleif.parse_record(item(LEI_A, "Acme"), BASE))

    def test_a_reply_that_is_not_the_expected_shape_is_an_error(self) -> None:
        client = gleif.GleifClient(BASE, transport=httpx.MockTransport(lambda r: httpx.Response(200, text="<html>")))
        self.assertEqual(client.search("x").outcome, QueryOutcome.ERROR)

    def test_redirects_are_not_followed(self) -> None:
        seen = []
        client = gleif.GleifClient(BASE, transport=httpx.MockTransport(
            lambda r: seen.append(r) or httpx.Response(302, headers={"Location": "https://elsewhere.example/"})))
        self.assertEqual((client.search("x").outcome, len(seen)), (QueryOutcome.ERROR, 1))

    def test_a_network_error_is_unavailable(self) -> None:
        def fail(request):
            raise httpx.ConnectError("down")
        self.assertEqual(gleif.GleifClient(BASE, transport=httpx.MockTransport(fail)).search("x").outcome, QueryOutcome.UNAVAILABLE)

    def test_a_parent_request_needs_a_real_lei(self) -> None:
        self.assertEqual(gleif.GleifClient(BASE).parent("../../x", "direct-parent").outcome, QueryOutcome.ERROR)


class SwitchTests(ResearchTestCase):
    def build(self, url: str):
        with mock.patch.object(gleif, "configurations", replace(configurations, gleif_base_url=url)):
            return gleif.build_gleif_client()

    def test_it_needs_an_https_address_and_an_enabled_provider(self) -> None:
        self.assertIsNone(self.build(BASE))
        row = ProviderConfig.objects.create(provider_code="GLEIF")
        self.assertIsNone(self.build(BASE))
        ProviderConfig.objects.filter(pk=row.pk).update(is_enabled=True)
        self.assertIsNotNone(self.build(BASE))
        self.assertIsNone(self.build(""))
        self.assertIsNone(self.build("http://gleif.example/api/v1"))

    def test_when_it_is_off_nothing_happens(self) -> None:
        with mock.patch.object(gleif, "build_gleif_client", return_value=None):
            self.assertFalse(agent.lookup_legal_entity(mock.Mock(), self.company))
        self.assertFalse(ResearchGap.objects.exists())


class IdentityStepTests(ResearchTestCase):
    def test_the_identity_step_runs_the_lookup_and_counts_its_evidence(self) -> None:
        from tradepilot_apps.research.agents.identity import IdentityHandler
        from tradepilot_apps.research.services.handlers import register
        from tradepilot_apps.research.services.runs import ResearchRuns

        register(IdentityHandler())
        with mock.patch("tradepilot_apps.research.agents.identity.lookup_legal_entity", return_value=True) as lookup:
            run = ResearchRuns.start(self.company.pk, self.user.pk)
            self.deliver_all()
        lookup.assert_called_once()
        self.assertTrue(run.steps.get().added_evidence)


def full_item(lei=LEI_A, name="Acme Widgets Inc"):
    base = item(lei, name, others=())
    entity = base["attributes"]["entity"]
    entity.update(otherNames=[{"name": "Acme Gadgets", "type": "PREVIOUS_LEGAL_NAME"}, {"name": "AcmeCo", "type": "TRADING_OR_OPERATING_NAME"}],
                  category="GENERAL", creationDate="1977-01-03T00:00:00Z",
                  headquartersAddress={"addressLines": ["One Way"], "city": "Cupertino", "region": "US-CA", "country": "US", "postalCode": "95014"})
    base["attributes"].update(bic=["ACMEUS66XXX"], registration={"status": "ISSUED", "nextRenewalDate": "2027-03-08T17:27:20Z", "validatedAt": {"id": "RA000001"}})
    base["relationships"] = {
        "isins": {"links": {"related": f"{BASE}/lei-records/{lei}/isins"}},
        "direct-children": {"links": {"related": f"{BASE}/lei-records/{lei}/direct-children"}},
        "direct-parent": {"links": {"reporting-exception": f"{BASE}/lei-records/{lei}/direct-parent-reporting-exception"}},
        "lei-issuer": {"links": {"related": f"{BASE}/lei-records/{lei}/lei-issuer"}},
        "outside": {"links": {"related": "https://elsewhere.example/steal"}},
    }
    return base


class FullDetailTests(GleifTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.results = [full_item()]
        self.throttled = False
        self.broken: set[str] = set()

    def respond(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path.removeprefix("/api/v1")
        tail = path.rstrip("/").split("/")[-1]
        if self.throttled:
            return httpx.Response(429, json={})
        if tail in self.broken or (tail == "lei-issuer" and "page[size]" in request.url.params):  # as GLEIF really behaves
            self.requests.append(request)
            return httpx.Response(500, json={})
        if path == "/lei-records" or tail in ("direct-parent", "ultimate-parent"):
            return super().respond(request)
        self.requests.append(request)
        if tail == "isins":
            number = int(request.url.params.get("page[number]", 1))
            body = {"data": [{"type": "isins", "attributes": {"isin": f"US{number}"}}], "meta": {"pagination": {"total": 3}},
                    "links": {"next": f"{BASE}/lei-records/{LEI_A}/isins?page[number]={number + 1}"} if number < 3 else {}}
            return httpx.Response(200, json=body)
        answers = {
            "direct-children": {"data": [item(LEI_B, "Acme Sub Ltd", "GB")]},
            "direct-parent-reporting-exception": {"data": {"attributes": {"reason": "NATURAL_PERSONS"}}},
            "lei-issuer": {"data": {"attributes": {"name": "Issuer"}, "relationships": {"jurisdictions": {"links": {"related": f"{BASE}/lei-issuers/X/jurisdictions"}}}}},
            "jurisdictions": {"data": [{"attributes": {"code": "US"}}]},
            "RA000001": {"data": {"attributes": {"internationalName": "Business Records", "internationalOrganizationName": "Secretary of State"}}},
            "ABCD": {"data": {"attributes": {"names": [{"localName": "For-Profit Corporation"}]}}},
            "US-CA": {"data": {"attributes": {"names": [{"name": "California"}]}}},
        }
        return httpx.Response(200, json=answers[tail]) if tail in answers else httpx.Response(404, json={})

    def entity(self):
        return LegalEntity.objects.get(lei=LEI_A)

    def fetch_all(self, **options):
        return GleifDetails.run(self.company.pk, self.entity().pk, **options)

    def test_the_record_fills_every_fact_at_once(self) -> None:
        self.look()
        expected = {agent.F_HQ_ADDRESS: "One Way, Cupertino, US-CA, 95014, US", agent.F_JURISDICTION: "US", agent.F_REGISTRATION_NUMBER: "123",
                    agent.F_ENTITY_STATUS: "ACTIVE", agent.F_CATEGORY: "GENERAL", agent.F_CREATED: "1977-01-03", agent.F_LEI_STATUS: "ISSUED",
                    agent.F_LEI_RENEWAL: "2027-03-08", agent.F_CITY: "Cupertino", agent.F_OFFICE: "One Way, Cupertino, US-CA, 95014, US"}
        for key, value in expected.items():
            self.assertEqual(self.values(key), [value], key)
        self.assertEqual(self.values(agent.F_BIC), ["ACMEUS66XXX"])
        self.assertEqual(self.values(agent.F_OTHER_NAMES), ["Acme Gadgets", "AcmeCo"])
        self.assertEqual(set(CompanyAlias.objects.values_list("alias_type", "value")), {("FORMER_NAME", "Acme Gadgets"), ("TRADING_NAME", "AcmeCo")})
        self.assertIn("record", LegalEntityRegistryPage.objects.values_list("dataset", flat=True))

    def test_an_address_already_known_is_not_turned_into_a_conflict(self) -> None:
        from tradepilot_apps.evidence.services.evidence_intake import EvidenceIntake

        EvidenceIntake.add_claim(company=self.company, definition=self.fields[agent.F_CITY], value="Somewhere", source_type="OFFICIAL_COMPANY")
        self.look()
        self.assertEqual(self.values(agent.F_CITY), ["Somewhere"])

    def test_the_background_fetch_is_asked_for_after_the_lookup_commits(self) -> None:
        with self.captureOnCommitCallbacks(execute=True):
            self.look()
        self.assertEqual(self.queue.gleif_sent, [(self.company.pk, self.entity().pk)])

    def test_every_link_and_every_page_is_stored_and_nothing_outside_gleif_is_asked(self) -> None:
        self.look()
        self.assertIsNone(self.fetch_all())
        stored = {(p.dataset, p.page_number) for p in LegalEntityRegistryPage.objects.filter(legal_entity=self.entity())}
        for expected in (("isins.related", 1), ("isins.related", 3), ("direct-children.related", 1), ("direct-parent.reporting-exception", 1),
                         ("lei-issuer.related", 1), ("lei-issuer.jurisdictions", 1), ("registration-authority", 1), ("validation-authority", 1),
                         ("legal-form", 1), ("headquarters-region", 1), ("legal-country", 1)):
            self.assertIn(expected, stored)
        self.assertFalse([r for r in self.requests if r.url.host != "gleif.example"])
        self.assertEqual(LegalEntityRegistryPage.objects.get(dataset="outside.related").payload, {"error": None})

    def test_the_finished_fetch_decodes_codes_lists_subsidiaries_and_says_why_there_is_no_parent(self) -> None:
        self.look()
        self.fetch_all()
        entity = self.entity()
        self.assertEqual((entity.registry_name, entity.legal_form), ("Business Records - Secretary of State", "For-Profit Corporation"))
        self.assertEqual(self.values(agent.F_STATE), ["California"])
        self.assertEqual(self.values(agent.F_SUBSIDIARIES), [f"Acme Sub Ltd (LEI {LEI_B}, GB)"])
        self.assertTrue(ResearchGap.objects.filter(field_definition=self.fields[agent.F_DIRECT], description__contains="NATURAL_PERSONS").exists())

    def test_it_works_in_slices_and_never_reads_a_page_twice(self) -> None:
        self.look()
        before, slices = len(self.requests), 0
        while self.fetch_all(calls=2) is not None:
            slices += 1
        self.assertGreater(slices, 3)
        urls = [str(r.url) for r in self.requests[before:]]
        self.assertEqual(len(urls), len(set(urls)))
        count = len(self.requests)
        self.assertIsNone(self.fetch_all())
        self.assertEqual((len(self.requests), len(self.values(agent.F_SUBSIDIARIES))), (count, 1))

    def test_a_rate_limit_waits_and_loses_nothing(self) -> None:
        self.look()
        pages = LegalEntityRegistryPage.objects.count()
        self.throttled = True
        self.assertEqual(self.fetch_all(), 60)
        self.assertEqual(LegalEntityRegistryPage.objects.count(), pages)

    def test_only_list_links_get_a_page_size(self) -> None:
        self.look()
        self.fetch_all()
        sized = {r.url.path.rsplit("/", 1)[-1] for r in self.requests if "page[size]" in r.url.params} - {"lei-records"}
        self.assertEqual(sized, {"isins", "direct-children", "jurisdictions"})

    def test_a_link_that_keeps_failing_is_given_up_and_holds_nothing_back(self) -> None:
        self.look()
        self.broken = {"isins"}
        self.assertEqual(self.fetch_all(), 60)
        self.assertTrue(LegalEntityRegistryPage.objects.filter(dataset="legal-form", failed_attempts=0).exists())  # later links were read
        self.assertEqual(self.fetch_all(), 60)
        self.assertIsNone(self.fetch_all())
        page = LegalEntityRegistryPage.objects.get(dataset="isins.related")
        self.assertEqual((page.failed_attempts, page.payload), (3, {"error": 500}))
        self.assertEqual(sum(r.url.path.endswith("/isins") for r in self.requests), 3)
        self.assertEqual(self.values(agent.F_SUBSIDIARIES), [f"Acme Sub Ltd (LEI {LEI_B}, GB)"])

    def test_a_link_that_recovers_is_read(self) -> None:
        self.look()
        self.broken = {"isins"}
        self.fetch_all()
        self.broken = set()
        self.assertIsNone(self.fetch_all())
        self.assertEqual(LegalEntityRegistryPage.objects.filter(dataset="isins.related", failed_attempts=0).count(), 3)

    def test_a_next_link_with_a_refused_sort_is_asked_again_without_it(self) -> None:
        seen = []

        def answer(request):
            seen.append(dict(request.url.params))
            return httpx.Response(400 if "sort" in request.url.params else 200, json={"data": [{"a": 1}]})

        reply = gleif.GleifClient(BASE, transport=httpx.MockTransport(answer)).fetch(f"{BASE}/x/jurisdictions?sort=countryCode&page%5Bnumber%5D=2")
        self.assertEqual((reply.outcome, seen[-1]), (QueryOutcome.FOUND, {"page[number]": "2"}))

    def test_old_pages_are_read_again(self) -> None:
        self.look()
        self.fetch_all()
        count = len(self.requests)
        LegalEntityRegistryPage.objects.update(updated_at=timezone.now() - timedelta(days=31))
        self.fetch_all()
        self.assertGreater(len(self.requests), count)

    def test_a_deactivated_company_stops_the_fetch(self) -> None:
        self.look()
        entity, count = self.entity(), len(self.requests)
        Company.remove(self.company.pk)
        self.assertIsNone(GleifDetails.run(self.company.pk, entity.pk))
        self.assertEqual(len(self.requests), count)


class LegalEntityApiTests(EvidenceApiTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.entity = LegalEntity.objects.create(lei=LEI_A, legal_name="Acme", jurisdiction="US")
        CompanyLegalEntity.objects.create(company=self.company, legal_entity=self.entity)
        for number in (1, 2):
            LegalEntityRegistryPage.objects.create(legal_entity=self.entity, dataset="isins.related", page_number=number, source_url="u",
                                                   payload={"data": [number]}, row_count=1, total_rows=2, next_url="n" if number == 1 else "")

    def read(self, **params):
        return self.get("companies-legal-entity-data-get", company_id=self.company.pk, legal_entity_id=self.entity.pk, dataset="isins.related", **params)

    def test_the_list_shows_the_entity_and_how_complete_each_dataset_is(self) -> None:
        data = self.get("companies-legal-entity-get", company_id=self.company.pk).json()["data"]
        [row] = data["legalEntities"]
        self.assertEqual((row["lei"], row["linkType"]), (LEI_A, "CANDIDATE"))
        [dataset] = row["datasets"]
        self.assertEqual((dataset["pages"], dataset["rowsStored"], dataset["totalRows"], dataset["isComplete"]), (2, 2, 2, True))

    def test_a_page_is_returned_as_received(self) -> None:
        data = self.read(page=2).json()["data"]
        self.assertEqual((data["payload"], data["page"], data["pages"]), ({"data": [2]}, 2, 2))

    def test_only_this_companys_entities_and_stored_pages_are_readable(self) -> None:
        other = Company.create("Other", self.admin.pk)
        self.assertEqual(self.get("companies-legal-entity-data-get", company_id=other.pk, legal_entity_id=self.entity.pk, dataset="isins.related").status_code, 404)
        self.assertEqual(self.read(page=9).status_code, 404)
        self.assertEqual(self.get("companies-legal-entity-get", company_id=999999).status_code, 404)
        self.sign_out()
        self.assertEqual(self.read().status_code, 401)
