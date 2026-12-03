import logging
from dataclasses import replace
from datetime import timedelta
from unittest import mock

import httpx
from django.core.management import CommandError, call_command
from django.utils import timezone

from tradepilot.config import configurations
from tradepilot_apps.common.models import AgentType, ProviderCode, SourceType
from tradepilot_apps.companies.models import Company, CompanyProviderRecord, Contact
from tradepilot_apps.evidence.models import ConflictSet, EvidenceClaim
from tradepilot_apps.evidence.services.evidence_intake import EvidenceIntake
from tradepilot_apps.evidence.tests.api_base import EvidenceApiTestCase
from tradepilot_apps.evidence.tests.factories import make_definition
from tradepilot_apps.research.agents import apollo as agent
from tradepilot_apps.research.models import ProviderCallLog, ProviderConfig, ResearchGap
from tradepilot_apps.research.providers import apollo
from tradepilot_apps.research.services.limits import LocalStore, ProviderGuard
from tradepilot_apps.research.tests.helpers import ResearchTestCase

KEY = "test-apollo-key-zzz"
ORG = {"organization": {
    "id": "org1", "name": "Acme Widgets Inc.", "primary_domain": "acme.example", "industry": "retail", "estimated_num_employees": 250,
    "annual_revenue_printed": "40M", "founded_year": 1999, "phone": None, "primary_phone": {"number": "+1 555 0100"},
    "short_description": "Makes widgets.", "total_funding_printed": "5M", "latest_funding_stage": "Series A",
    "publicly_traded_exchange": "nyse", "publicly_traded_symbol": "ACM", "city": "Austin", "state": "Texas", "country": "United States",
    "raw_address": "1 Road, Austin", "linkedin_url": "https://linkedin.com/company/acme", "twitter_url": "https://x.com/acme",
    "facebook_url": None, "keywords": ["widgets", "gadgets"], "technology_names": ["Shopify"]}}
JOBS = {"organization_job_postings": [{"title": "Buyer", "city": "Austin", "country": "United States", "posted_at": "2026-11-01T00:00:00Z"}, "junk"]}
SEARCH = {"total_entries": 7, "people": [{"id": "p2", "title": "Founder"}, {"id": "p1", "title": "Head of Procurement"}, {"id": "p3", "title": "Intern"}]}


def person(name, title, email="", status="verified", domain="acme.example", confidence="high"):
    return {"person": {"name": name, "title": title, "email": email, "email_status": status, "match_confidence": confidence,
                       "organization": {"primary_domain": domain}, "phone_numbers": [{"raw_number": "+1 555 9999"}]}}


class ApolloTestCase(ResearchTestCase):
    def setUp(self) -> None:
        super().setUp()
        many = (agent.F_KEYWORDS, agent.F_TECHNOLOGIES, agent.F_JOBS, agent.F_CONTACTS)
        kinds = {agent.F_FOUNDED: "NUMBER", agent.F_COUNTRY: "COUNTRY", agent.F_LINKEDIN: "URL", agent.F_TWITTER: "URL", agent.F_FACEBOOK: "URL"}
        self.fields = {key: make_definition(key, owner_type="RESEARCH", cardinality="MANY" if key in many else "ONE", data_type=kinds.get(key, "TEXT"))
                       for key in (*agent.ORGANIZATION_KEYS, agent.F_JOBS, *agent.PEOPLE_KEYS)}
        self.company = Company.create("Acme Widgets", self.user.pk, primary_domain="acme.example")
        for key in agent.EMAIL_FIELDS:
            if key not in self.fields:
                self.fields[key] = make_definition(key, owner_type="RESEARCH", cardinality="MANY" if key.endswith("staff_contacts") else "ONE")
        self.requests, self.status = [], {}
        self.org, self.search = ORG, SEARCH
        self.people = {"p1": person("Dana Smith", "Head of Procurement", "dana@acme.example"), "p2": person("Lee Wong", "Founder", "lee@gmail.com")}
        self.client_ = apollo.ApolloClient(KEY, transport=httpx.MockTransport(self.respond))
        self.patch(apollo, "build_apollo_client", lambda: self.client_)
        self.patch(apollo, "default_apollo_guard", lambda: ProviderGuard(LocalStore(), 1000, prefix="test:apollo"))
        self.settings_()

    def patch(self, module, name, value) -> None:
        patcher = mock.patch.object(module, name, value)
        patcher.start()
        self.addCleanup(patcher.stop)

    def settings_(self, people=0, credits=100) -> None:
        values = replace(configurations, apollo_max_people_per_company=people, apollo_max_credits_per_day=credits)
        self.patch(agent, "configurations", values)
        self.patch(apollo, "configurations", values)

    def respond(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        path = request.url.path.removeprefix("/api/v1")
        name = "jobs" if path.endswith("job_postings") else {"/organizations/enrich": "org", "/mixed_people/api_search": "search", "/people/match": "person"}[path]
        if name in self.status:
            return httpx.Response(self.status[name], json={})
        if name == "person":
            return httpx.Response(200, json=self.people.get(request.url.params.get("id") or request.url.params.get("name"), {}))
        return httpx.Response(200, json={"org": self.org, "jobs": JOBS, "search": self.search}[name])

    def run_apollo(self) -> bool:
        return agent.enrich(self.company)

    def values(self, key):
        return list(EvidenceClaim.objects.filter(company=self.company, field_definition=self.fields[key], superseded_by__isnull=True)
                    .order_by("claim_id").values_list("value", flat=True))

    def called(self, fragment):
        return [r for r in self.requests if fragment in r.url.path]


class CompanyDataTests(ApolloTestCase):
    def test_company_facts_and_job_postings_become_unverified_apollo_evidence(self) -> None:
        self.assertTrue(self.run_apollo())
        expected = {agent.F_INDUSTRY: "retail", agent.F_SIZE: "250 employees (Apollo estimate)", agent.F_REVENUE: "40M (Apollo estimate)",
                    agent.F_FOUNDED: 1999, agent.F_PHONE: "+1 555 0100", agent.F_FUNDING: "5M (latest stage: Series A)", agent.F_SYMBOL: "nyse:ACM",
                    agent.F_CITY: "Austin", agent.F_STATE: "Texas", agent.F_COUNTRY: "US", agent.F_TWITTER: "https://x.com/acme"}
        for key, value in expected.items():
            self.assertEqual(self.values(key), [value], key)
        self.assertEqual(self.values(agent.F_KEYWORDS), ["widgets", "gadgets"])
        self.assertEqual(self.values(agent.F_JOBS), ["Buyer (Austin, United States), posted 2026-11-01"])
        claim = EvidenceClaim.objects.filter(field_definition=self.fields[agent.F_SIZE]).get()
        self.assertEqual((claim.source_type, claim.verification_status, claim.is_ai_generated, claim.source.compliance_status),
                         (SourceType.ENRICHMENT_APOLLO, "UNVERIFIED", False, "LICENSED_SOURCE"))
        self.company.refresh_from_db()
        self.assertIsNone(self.company.identity_confidence)

    def test_the_key_travels_only_in_the_header_and_never_into_the_logs_or_the_database(self) -> None:
        with self.assertLogs(level=logging.DEBUG) as logs:
            self.run_apollo()
        self.assertTrue(all(r.headers["x-api-key"] == KEY and KEY not in str(r.url) for r in self.requests))
        stored = str(list(ProviderCallLog.objects.values())) + str(list(CompanyProviderRecord.objects.values()))
        self.assertNotIn(KEY, stored + " ".join(logs.output))

    def test_a_known_value_is_not_turned_into_a_conflict(self) -> None:
        EvidenceIntake.add_claim(company=self.company, definition=self.fields[agent.F_CITY], value="Dallas", source_type="OFFICIAL_COMPANY")
        self.run_apollo()
        self.assertEqual((self.values(agent.F_CITY), ConflictSet.objects.count()), (["Dallas"], 0))

    def test_nothing_is_bought_twice_within_thirty_days(self) -> None:
        self.run_apollo()
        self.run_apollo()
        self.assertEqual((len(self.called("enrich")), len(self.called("job_postings"))), (1, 1))
        self.assertEqual(apollo.credits_used_today(), 2)
        CompanyProviderRecord.objects.update(updated_at=timezone.now() - timedelta(days=31))
        self.run_apollo()
        self.assertEqual(len(self.called("enrich")), 2)

    def test_the_daily_credit_limit_sends_nothing_paid(self) -> None:
        self.settings_(credits=0)
        self.assertFalse(self.run_apollo())
        self.assertEqual(self.requests, [])

    def test_another_company_at_the_domain_stores_no_facts_and_asks_no_more(self) -> None:
        for change in ({"name": "Other Brand"}, {"primary_domain": "other.example"}):
            with self.subTest(change=change):
                CompanyProviderRecord.objects.all().delete()
                self.requests.clear()
                self.org = {"organization": {**ORG["organization"], **change}}
                self.assertFalse(self.run_apollo())
                self.assertEqual((len(self.requests), EvidenceClaim.objects.count()), (1, 0))

    def test_without_a_domain_nothing_is_sent(self) -> None:
        Company.objects.filter(pk=self.company.pk).update(primary_domain=None)
        self.company.refresh_from_db()
        self.assertFalse(self.run_apollo())
        self.assertEqual(self.requests, [])

    def test_failures_become_a_gap_and_are_not_cached(self) -> None:
        for status in (401, 422, 429, 500):
            with self.subTest(status=status):
                self.status = {"org": status}
                self.assertFalse(self.run_apollo())
                self.assertFalse(CompanyProviderRecord.objects.exists())
        self.assertTrue(ResearchGap.objects.filter(reason="UNAVAILABLE").exists())

    def test_an_unexpected_error_never_escapes(self) -> None:
        with mock.patch.object(agent, "_enrich", side_effect=RuntimeError("x")), self.assertLogs(level=logging.ERROR):
            self.assertFalse(self.run_apollo())

    def test_redirects_are_not_followed(self) -> None:
        seen = []
        client = apollo.ApolloClient(KEY, transport=httpx.MockTransport(
            lambda r: seen.append(r) or httpx.Response(302, headers={"Location": "https://elsewhere.example/"})))
        client.organization("acme.example")
        self.assertEqual(len(seen), 1)


class PeopleTests(ApolloTestCase):
    def test_with_the_limit_at_zero_nobody_is_fetched_or_stored_only_counted(self) -> None:
        self.run_apollo()
        self.assertEqual((self.called("people/match"), self.values(agent.F_CONTACTS)), ([], []))
        self.assertTrue(ResearchGap.objects.filter(description__contains="Apollo lists 7 people").exists())
        self.assertFalse(CompanyProviderRecord.objects.filter(dataset="people_enriched").exists())

    def test_switched_on_buyers_come_first_and_only_a_verified_work_email_is_kept(self) -> None:
        self.settings_(people=2)
        self.run_apollo()
        self.assertEqual([r.url.params["id"] for r in self.called("people/match")], ["p1", "p2"])
        self.assertEqual(self.values(agent.F_CONTACTS), ["Dana Smith, Head of Procurement, dana@acme.example", "Lee Wong, Founder"])
        self.assertEqual((self.values(agent.F_BUYER), self.values(agent.F_EXEC)), (["Dana Smith"], ["Lee Wong"]))
        for request in self.called("people/match"):
            self.assertEqual((request.url.params["reveal_phone_number"], request.url.params["reveal_personal_emails"]), ("false", "false"))
        everything = str(list(EvidenceClaim.objects.values())) + str(list(CompanyProviderRecord.objects.values()))
        self.assertNotIn("555 9999", everything)
        self.assertNotIn("gmail", everything)

    def test_an_unverified_work_email_is_not_kept(self) -> None:
        self.settings_(people=1)
        self.people["p1"] = person("Dana Smith", "Head of Procurement", "dana@acme.example", status="guessed")
        self.run_apollo()
        self.assertEqual(self.values(agent.F_CONTACTS), ["Dana Smith, Head of Procurement"])

    def refusal_gaps(self):
        return list(ResearchGap.objects.filter(company=self.company, status="OPEN", description__contains="Apollo refused")
                    .values_list("reason", "description"))

    def test_a_refused_search_leaves_a_note_saying_why_and_what_is_missing(self) -> None:
        for limit in (5, 0):
            with self.subTest(limit=limit):
                self.settings_(people=limit)
                self.status = {"search": 403}
                self.run_apollo()
                [(reason, text)] = self.refusal_gaps()
                self.assertEqual(reason, "UNAVAILABLE")
                self.assertIn("HTTP 403", text)
                self.assertIn("Still missing: buyer, email, executive", text)

    def test_a_refused_lookup_by_name_is_noted_and_nothing_more_is_asked(self) -> None:
        self.settings_(people=5)
        self.known(agent.F_BUYER, "Pat Jones")
        self.status = {"person": 403}
        self.run_apollo()
        self.assertEqual((len(self.refusal_gaps()), len(self.called("people/match")), self.called("api_search")), (1, 1, []))

    def test_a_refused_lookup_of_a_candidate_is_noted(self) -> None:
        self.settings_(people=5)
        self.status = {"person": 403}
        self.run_apollo()
        self.assertEqual((len(self.refusal_gaps()), len(self.called("people/match"))), (1, 1))

    def test_an_outage_is_not_called_a_refusal(self) -> None:
        self.settings_(people=5)
        self.status = {"search": 500}
        self.run_apollo()
        self.assertEqual(self.refusal_gaps(), [])

    def known(self, key, value) -> None:
        EvidenceIntake.add_claim(company=self.company, definition=self.fields[key], value=value, source_type="OFFICIAL_COMPANY")

    def test_the_default_limit_is_five(self) -> None:
        from tradepilot.config import Configurations

        self.assertEqual(Configurations.from_reader({"SECRET_KEY": "x" * 40}.get).apollo_max_people_per_company, 5)

    def test_nothing_is_bought_when_web_research_found_everyone_and_an_email(self) -> None:
        self.settings_(people=5)
        for key, value in ((agent.F_BUYER, "Pat Jones"), (agent.F_EXEC, "Kim Park"), (agent.F_EMAIL, "pat@acme.example")):
            self.known(key, value)
        self.run_apollo()
        self.assertEqual((self.called("people/match"), self.called("api_search")), ([], []))

    def test_an_email_in_the_staff_list_counts_as_found(self) -> None:
        self.known("people.public_staff_contacts", "Pat Jones, Sales, pat@acme.example")
        self.assertNotIn("email", agent.missing(self.company))

    def test_a_person_research_named_is_asked_by_name_and_that_is_enough(self) -> None:
        self.settings_(people=5)
        self.known(agent.F_BUYER, "Pat Jones")
        self.known(agent.F_EXEC, "Kim Park")
        self.people["Pat Jones"] = person("Pat Jones", "Head of Procurement", "pat@acme.example")
        self.run_apollo()
        [request] = self.called("people/match")
        self.assertEqual((request.url.params["name"], request.url.params["domain"], request.url.params["reveal_phone_number"]),
                         ("Pat Jones", "acme.example", "false"))
        self.assertEqual((self.values(agent.F_EMAIL), self.values(agent.F_BUYER), self.called("api_search")), (["pat@acme.example"], ["Pat Jones"], []))

    def check_a_name_answer_is_refused(self, answer) -> None:
        self.settings_(people=1)
        self.known(agent.F_BUYER, "Pat Jones")
        self.people["Pat Jones"] = answer
        self.run_apollo()
        self.assertEqual((self.values(agent.F_EMAIL), self.values(agent.F_CONTACTS)), ([], []))

    def test_somebody_else_answering_to_a_name_is_not_used(self) -> None:
        self.check_a_name_answer_is_refused(person("Sam Other", "Head of Procurement", "sam@acme.example"))

    def test_an_unsure_name_match_is_not_used(self) -> None:
        self.check_a_name_answer_is_refused(person("Pat Jones", "Head of Procurement", "pat@acme.example", confidence="low"))

    def test_only_what_is_missing_is_bought_and_it_stops_there(self) -> None:
        self.settings_(people=5)
        self.known(agent.F_EXEC, "Kim Park")
        self.known(agent.F_EMAIL, "kim@acme.example")
        self.run_apollo()
        self.assertEqual([r.url.params["id"] for r in self.called("people/match")], ["p1"])

    def test_never_more_than_the_limit_even_across_runs(self) -> None:
        self.settings_(people=5)
        self.search = {"total_entries": 9, "people": [{"id": f"x{n}", "title": "Buyer"} for n in range(9)]}
        self.run_apollo()
        self.run_apollo()
        self.assertEqual(len(self.called("people/match")), 5)

    def test_after_thirty_days_people_may_be_asked_again(self) -> None:
        self.settings_(people=1)
        self.search = {"total_entries": 1, "people": [{"id": "x1", "title": "Buyer"}]}
        self.run_apollo()
        self.run_apollo()
        self.assertEqual(len(self.called("people/match")), 1)
        CompanyProviderRecord.objects.update(updated_at=timezone.now() - timedelta(days=31))
        self.run_apollo()
        self.assertEqual(len(self.called("people/match")), 2)

    def test_titles_that_fill_no_need_are_not_bought(self) -> None:
        self.settings_(people=5)
        self.search = {"total_entries": 1, "people": [{"id": "p3", "title": "Intern"}]}
        self.run_apollo()
        self.assertEqual(self.called("people/match"), [])

    def test_do_not_contact_another_employer_and_no_match_are_dropped(self) -> None:
        self.settings_(people=3)
        blocked = Contact.create(self.company.pk, "Dana Smith", self.user.pk)
        Contact.objects.filter(pk=blocked.pk).update(do_not_contact=True)
        self.people["p2"] = person("Lee Wong", "Founder", domain="other.example")
        self.people["p3"] = person("Sam Hill", "Intern", confidence="none")
        self.run_apollo()
        self.assertEqual(self.values(agent.F_CONTACTS), [])

    def test_names_are_not_logged(self) -> None:
        self.settings_(people=2)
        with self.assertLogs(level=logging.DEBUG) as logs:
            self.run_apollo()
        self.assertNotIn("Dana", " ".join(logs.output))


class SwitchTests(ResearchTestCase):
    def build(self, key: str):
        from tradepilot.config import Secret

        with mock.patch.object(apollo, "configurations", replace(configurations, apollo_api_key=Secret(key))):
            return apollo.build_apollo_client()

    def test_it_needs_a_key_and_an_enabled_provider(self) -> None:
        self.assertIsNone(self.build(KEY))
        row = ProviderConfig.objects.create(provider_code="APOLLO")
        self.assertIsNone(self.build(KEY))
        ProviderConfig.objects.filter(pk=row.pk).update(is_enabled=True)
        self.assertIsNotNone(self.build(KEY))
        self.assertIsNone(self.build(""))

    def test_the_command_refuses_while_off(self) -> None:
        with mock.patch.object(apollo, "build_apollo_client", return_value=None), self.assertRaises(CommandError):
            call_command("apollo_enrich", "--check")

    def test_it_runs_as_the_last_step_and_does_nothing_while_off(self) -> None:
        from tradepilot_apps.research.services.handlers import AGENT_ORDER, register
        from tradepilot_apps.research.services.runs import ResearchRuns

        register(agent.ApolloHandler())
        with mock.patch.object(apollo, "build_apollo_client", return_value=None):
            run = ResearchRuns.start(self.company.pk, self.user.pk)
            self.deliver_all()
        self.assertEqual((run.steps.get().agent_type, run.steps.get().status), (AgentType.EVIDENCE, "DONE"))
        self.assertGreater(AGENT_ORDER.index(AgentType.EVIDENCE), AGENT_ORDER.index(AgentType.TANSHU_FIT))


class ProviderDataApiTests(EvidenceApiTestCase):
    def test_the_stored_answer_is_readable_by_a_signed_in_user_only(self) -> None:
        CompanyProviderRecord.objects.create(company=self.company, provider_code=ProviderCode.APOLLO, dataset="organization", payload={"a": 1})
        data = self.get("companies-provider-data-get", company_id=self.company.pk).json()["data"]
        self.assertEqual([(r["provider"], r["dataset"], r["payload"]) for r in data["records"]], [("APOLLO", "organization", {"a": 1})])
        self.assertEqual(self.get("companies-provider-data-get", company_id=999999).status_code, 404)
        self.sign_out()
        self.assertEqual(self.get("companies-provider-data-get", company_id=self.company.pk).status_code, 401)
