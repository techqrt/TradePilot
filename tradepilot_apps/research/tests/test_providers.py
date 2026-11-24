import io
import logging
from types import SimpleNamespace
from unittest import mock

import httpx
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase, TestCase
from google.genai import errors

from tradepilot.config import Configurations
from tradepilot_apps.accounts.models import User, UserRole
from tradepilot_apps.common.exceptions import ForbiddenError
from tradepilot_apps.common.models import QueryOutcome, SourceType, VerificationStatus
from tradepilot_apps.companies.models import AliasType, Company, CompanyAlias, Contact
from tradepilot_apps.dictionary.models import DictionaryStatus, OwnerType
from tradepilot_apps.evidence.services.evidence_intake import EvidenceIntake
from tradepilot_apps.evidence.tests.factories import make_definition, make_source
from tradepilot_apps.notes_actions.models import Note
from tradepilot_apps.research.models import ProviderCallLog, ProviderConfig
from tradepilot_apps.research.providers.base import Citation, GroundedAnswer, TextAnswer
from tradepilot_apps.research.providers.fake import FakeProvider, found
from tradepilot_apps.research.providers.gateway import PROVIDER_CODE, ResearchDisabled, ResearchGateway, build_provider
from tradepilot_apps.research.providers.gemini import GeminiProvider
from tradepilot_apps.research.providers.public_facts import public_facts

KEY = "synthetic-test-key-not-real-0123456789"
PASSWORD = "correct-horse-battery-9"


def candidate(text="Example Co is at example.com.", chunks=(("https://grounding.example/r/1", "example.com"),), queries=("example co",)):
    metadata = SimpleNamespace(
        grounding_chunks=[SimpleNamespace(web=SimpleNamespace(uri=uri, title=title)) for uri, title in chunks],
        web_search_queries=list(queries),
    )
    content = SimpleNamespace(parts=[SimpleNamespace(text=text)])
    return SimpleNamespace(content=content, grounding_metadata=metadata)


def response(*candidates, block_reason=None, tokens=(120, 40)):
    return SimpleNamespace(
        candidates=list(candidates), prompt_feedback=SimpleNamespace(block_reason=block_reason),
        usage_metadata=SimpleNamespace(prompt_token_count=tokens[0], candidates_token_count=tokens[1]),
    )


class ClientStub:
    """Stands in for the SDK client: `models.generate_content` returns or raises what the test says."""

    def __init__(self, result=None, error=None) -> None:
        self.calls = []
        self.models = SimpleNamespace(generate_content=self._generate)
        self._result, self._error = result, error

    def _generate(self, **kwargs):
        self.calls.append(kwargs)
        if self._error is not None:
            raise self._error
        return self._result


def provider_with(result=None, error=None) -> tuple[GeminiProvider, ClientStub]:
    stub = ClientStub(result, error)
    return GeminiProvider(api_key=KEY, model="gemini-test-model", client=stub), stub


class GeminiProviderTests(SimpleTestCase):
    def test_a_grounded_answer_is_found_with_its_pages_queries_and_token_counts(self) -> None:
        provider, stub = provider_with(response(candidate(chunks=(("https://g.example/1", "example.com"), ("https://g.example/2", "news.example"))))
                                       )
        answer = provider.search("who is Example Co?")
        self.assertEqual(answer.outcome, QueryOutcome.FOUND)
        self.assertTrue(answer.usable)
        self.assertEqual([c.domain for c in answer.citations], ["example.com", "news.example"])
        self.assertEqual((answer.search_queries, answer.tokens_in, answer.tokens_out, answer.model), (("example co",), 120, 40, "gemini-test-model"))
        self.assertEqual(stub.calls[0]["model"], "gemini-test-model")
        self.assertEqual(stub.calls[0]["contents"], "who is Example Co?")

    def test_the_request_asks_for_google_search_grounding_and_no_structured_output(self) -> None:
        provider, stub = provider_with(response(candidate()))
        provider.search("q")
        config = stub.calls[0]["config"]
        self.assertEqual(len(config.tools), 1)
        self.assertIsNotNone(config.tools[0].google_search)
        self.assertIsNone(config.response_mime_type)  # older models refuse JSON mode together with the search tool
        self.assertIsNone(config.response_schema)

    def test_the_same_page_cited_twice_counts_once_and_keeps_its_first_title(self) -> None:
        provider, _ = provider_with(response(candidate(chunks=(("https://g.example/1", "a.com"), ("https://g.example/1", "b.com")))))
        citations = provider.search("q").citations
        self.assertEqual([(c.url, c.title) for c in citations], [("https://g.example/1", "a.com")])

    def test_text_without_a_cited_page_is_never_found(self) -> None:
        provider, _ = provider_with(response(candidate(chunks=())))
        answer = provider.search("q")
        self.assertEqual(answer.outcome, QueryOutcome.NO_MATCH)
        self.assertFalse(answer.usable)

    def test_no_text_and_no_candidate_are_no_match(self) -> None:
        for result in (response(candidate(text="")), response()):
            with self.subTest(result=result):
                self.assertEqual(provider_with(result)[0].search("q").outcome, QueryOutcome.NO_MATCH)

    def test_a_blocked_prompt_is_unavailable(self) -> None:
        answer = provider_with(response(block_reason="SAFETY"))[0].search("q")
        self.assertEqual(answer.outcome, QueryOutcome.UNAVAILABLE)
        self.assertFalse(answer.usable)

    def test_provider_failures_become_outcomes_not_exceptions(self) -> None:
        cases = [
            (errors.ClientError(429, {"error": {"message": "slow down"}}), QueryOutcome.RATE_LIMITED, 429),
            (errors.ServerError(503, {"error": {"message": "overloaded"}}), QueryOutcome.UNAVAILABLE, 503),
            (errors.ClientError(403, {"error": {"message": "denied"}}), QueryOutcome.ERROR, 403),
            (errors.ClientError(400, {"error": {"message": "bad"}}), QueryOutcome.ERROR, 400),
            (errors.ServerError(500, {"error": {"message": "x"}}), QueryOutcome.UNAVAILABLE, 500),
            (errors.ServerError(599, {"error": {"message": "x"}}), QueryOutcome.UNAVAILABLE, 599),
            (httpx.ReadTimeout("slow"), QueryOutcome.UNAVAILABLE, None),
            (httpx.ConnectError("down"), QueryOutcome.UNAVAILABLE, None),
        ]
        for error, outcome, code in cases:
            with self.subTest(error=type(error).__name__, code=code):
                answer = provider_with(error=error)[0].search("q")
                self.assertEqual((answer.outcome, answer.status_code, answer.text, answer.citations), (outcome, code, "", ()))

    def test_a_programming_error_is_not_swallowed(self) -> None:
        with self.assertRaises(TypeError):
            provider_with(error=TypeError("bug"))[0].search("q")

    def test_the_failure_detail_never_holds_the_provider_message(self) -> None:
        answer = provider_with(error=errors.ClientError(400, {"error": {"message": "echo of the prompt: SECRET-PROMPT-TEXT"}}))[0].search("q")
        self.assertNotIn("SECRET-PROMPT-TEXT", answer.detail)
        self.assertNotIn(KEY, repr(answer))


class GeminiPlainCallTests(SimpleTestCase):
    def test_a_plain_call_asks_for_json_with_no_search_tool(self) -> None:
        provider, stub = provider_with(response(candidate(text='{"a": 1}', chunks=())))
        answer = provider.generate("extract")
        config = stub.calls[0]["config"]
        self.assertEqual((answer.outcome, answer.text, answer.tokens_in, answer.tokens_out), (QueryOutcome.FOUND, '{"a": 1}', 120, 40))
        self.assertTrue(answer.usable)
        self.assertIsNone(config.tools)  # no search: this call is billed in tokens only
        self.assertEqual(config.response_mime_type, "application/json")
        self.assertEqual(config.temperature, 0.0)
        self.assertEqual(stub.calls[0]["contents"], "extract")

    def test_a_longer_answer_can_be_asked_for_and_the_default_stays_small(self) -> None:
        provider, stub = provider_with(response(candidate(text='{"a": 1}', chunks=())))
        provider.generate("q")
        provider.generate("q", 8192)
        self.assertEqual([call["config"].max_output_tokens for call in stub.calls], [2048, 8192])
        self.assertEqual([call["config"].response_mime_type for call in stub.calls], ["application/json", "application/json"])
        self.assertIsNone(stub.calls[1]["config"].tools)

    def test_a_plain_answer_needs_no_cited_page(self) -> None:
        self.assertEqual(provider_with(response(candidate(text="hello", chunks=())))[0].generate("q").outcome, QueryOutcome.FOUND)

    def test_empty_blocked_and_failed_plain_calls_are_outcomes(self) -> None:
        self.assertEqual(provider_with(response(candidate(text="", chunks=())))[0].generate("q").outcome, QueryOutcome.NO_MATCH)
        self.assertEqual(provider_with(response())[0].generate("q").outcome, QueryOutcome.NO_MATCH)
        self.assertEqual(provider_with(response(block_reason="SAFETY"))[0].generate("q").outcome, QueryOutcome.UNAVAILABLE)
        for error, outcome, code in ((errors.ClientError(429, {"error": {}}), QueryOutcome.RATE_LIMITED, 429),
                                     (errors.ServerError(503, {"error": {}}), QueryOutcome.UNAVAILABLE, 503),
                                     (errors.ClientError(400, {"error": {"message": "echo SECRET-PROMPT"}}), QueryOutcome.ERROR, 400),
                                     (httpx.ReadTimeout("slow"), QueryOutcome.UNAVAILABLE, None)):
            with self.subTest(code=code):
                answer = provider_with(error=error)[0].generate("q")
                self.assertEqual((answer.outcome, answer.status_code, answer.text), (outcome, code, ""))
                self.assertNotIn("SECRET-PROMPT", answer.detail)

    def test_a_programming_error_is_not_swallowed(self) -> None:
        with self.assertRaises(TypeError):
            provider_with(error=TypeError("bug"))[0].generate("q")


class CitationTests(SimpleTestCase):
    def test_the_domain_comes_from_the_title_or_the_link(self) -> None:
        self.assertEqual(Citation("https://redirect.example/x", "WWW.Example.com").domain, "example.com")
        self.assertEqual(Citation("https://www.shop.example/page", "A page title").domain, "shop.example")
        self.assertEqual(Citation("not a url", "").domain, "")

    def test_only_a_found_answer_with_text_and_a_page_is_usable(self) -> None:
        self.assertTrue(found("text", ("https://a.example", "a.example")).usable)
        self.assertFalse(GroundedAnswer(outcome=QueryOutcome.FOUND, text="text").usable)
        self.assertFalse(GroundedAnswer(outcome=QueryOutcome.FOUND, citations=(Citation("https://a.example"),)).usable)
        self.assertFalse(GroundedAnswer(outcome=QueryOutcome.RATE_LIMITED, text="t", citations=(Citation("https://a.example"),)).usable)


class ConfigurationTests(SimpleTestCase):
    ENV = {"SECRET_KEY": "k" * 40}

    def build(self, **extra) -> Configurations:
        return Configurations.from_reader({**self.ENV, **extra}.get)

    def test_research_is_off_by_default(self) -> None:
        values = self.build()
        self.assertFalse(values.gemini_api_key)
        self.assertEqual((values.gemini_model, values.gemini_timeout_seconds), ("", 60))

    def test_the_key_is_masked_everywhere_it_could_be_printed(self) -> None:
        values = self.build(GEMINI_API_KEY=KEY, GEMINI_MODEL="m")
        self.assertTrue(values.gemini_api_key)
        for text in (repr(values), str(values), repr(values.gemini_api_key), f"{values.gemini_api_key}"):
            self.assertNotIn(KEY, text)
        self.assertEqual(values.gemini_api_key.reveal(), KEY)

    def test_the_timeout_has_bounds(self) -> None:
        for bad in ("4", "301", "x"):
            with self.subTest(bad=bad):
                from django.core.exceptions import ImproperlyConfigured
                with self.assertRaises(ImproperlyConfigured):
                    self.build(GEMINI_TIMEOUT_SECONDS=bad)
        self.assertEqual(self.build(GEMINI_TIMEOUT_SECONDS="120").gemini_timeout_seconds, 120)

    def test_build_provider_refuses_without_key_or_model(self) -> None:
        for key, model in (("", ""), (KEY, ""), ("", "m")):
            with self.subTest(key=bool(key), model=model):
                values = self.build(GEMINI_API_KEY=key, GEMINI_MODEL=model)
                with mock.patch("tradepilot_apps.research.providers.gateway.configurations", values), self.assertRaises(ResearchDisabled):
                    build_provider()

    def test_build_provider_uses_the_configured_model(self) -> None:
        values = self.build(GEMINI_API_KEY=KEY, GEMINI_MODEL="gemini-test-model")
        with mock.patch("tradepilot_apps.research.providers.gateway.configurations", values):
            provider = build_provider()
        self.assertEqual((provider.name, provider.model), ("gemini", "gemini-test-model"))


class GatewayTests(TestCase):
    def enable(self) -> None:
        ProviderConfig.objects.create(provider_code=PROVIDER_CODE, is_enabled=True)

    def test_nothing_is_called_until_an_admin_enables_the_provider(self) -> None:
        provider = FakeProvider([found("t", ("https://a.example", "a.example"))])
        with self.assertRaises(ResearchDisabled):
            ResearchGateway(provider).ask("q")
        ProviderConfig.objects.create(provider_code=PROVIDER_CODE, is_enabled=False)
        with self.assertRaises(ResearchDisabled):
            ResearchGateway(provider).ask("q")
        self.assertEqual((provider.prompts, ProviderCallLog.objects.count()), ([], 0))

    def test_a_call_is_logged_with_size_and_outcome_but_never_with_the_text(self) -> None:
        self.enable()
        provider = FakeProvider([found("ANSWER-TEXT", ("https://a.example", "a.example"))])
        answer = ResearchGateway(provider).ask("PROMPT-TEXT about Example Co", fields_asked=3)
        self.assertTrue(answer.usable)
        row = ProviderCallLog.objects.get()
        self.assertEqual((row.provider_code, row.outcome, row.endpoint_name), ("LLM_WEB_SEARCH", "FOUND", "fake:fake-model:search"))
        self.assertIn("fields_asked=3", row.request_summary)
        self.assertIn("citations=1", row.request_summary)
        self.assertGreaterEqual(row.duration_ms, 0)
        for text in (row.request_summary, row.endpoint_name):
            self.assertNotIn("PROMPT-TEXT", text)
            self.assertNotIn("ANSWER-TEXT", text)
            self.assertNotIn("Example Co", text)

    def test_a_failure_is_logged_as_its_outcome(self) -> None:
        self.enable()
        limited = GroundedAnswer(outcome=QueryOutcome.RATE_LIMITED, status_code=429, model="fake-model")
        answer = ResearchGateway(FakeProvider([limited])).ask("q")
        self.assertFalse(answer.usable)
        row = ProviderCallLog.objects.get()
        self.assertEqual((row.outcome, row.status_code), ("RATE_LIMITED", 429))

    def test_a_plain_call_is_logged_as_text_with_sizes_only(self) -> None:
        self.enable()
        provider = FakeProvider(texts=[TextAnswer(outcome=QueryOutcome.FOUND, text="ANSWER-TEXT", model="fake-model", tokens_in=900, tokens_out=80)])
        answer = ResearchGateway(provider).ask_text("PROMPT-TEXT", fields_asked=2)
        self.assertTrue(answer.usable)
        row = ProviderCallLog.objects.get()
        self.assertEqual((row.endpoint_name, row.outcome), ("fake:fake-model:text", "FOUND"))
        self.assertIn("tokens_in=900 tokens_out=80", row.request_summary)
        self.assertIn("citations=0", row.request_summary)
        for private in ("PROMPT-TEXT", "ANSWER-TEXT"):
            self.assertNotIn(private, row.request_summary)
        self.assertEqual(provider.text_prompts, ["PROMPT-TEXT"])
        self.assertEqual(provider.prompts, [])  # a plain call is not a search

    def test_a_plain_call_also_waits_for_the_admin_switch(self) -> None:
        with self.assertRaises(ResearchDisabled):
            ResearchGateway(FakeProvider()).ask_text("q")

    def test_the_server_log_has_no_prompt_and_no_answer(self) -> None:
        self.enable()
        provider = FakeProvider([found("ANSWER-TEXT", ("https://a.example", "a.example"))])
        with self.assertLogs(level=logging.DEBUG) as logged:
            ResearchGateway(provider).ask("PROMPT-TEXT")
        text = "\n".join(logged.output)
        self.assertIn("outcome=FOUND", text)
        self.assertNotIn("PROMPT-TEXT", text)
        self.assertNotIn("ANSWER-TEXT", text)


class PublicFactsTests(TestCase):
    def test_only_public_facts_reach_the_prompt(self) -> None:
        owner = User.objects.create_user("owner-private@example.com", PASSWORD, name="Private Ownername", role=UserRole.SALES)
        company = Company.create("Example Co", owner.pk, primary_domain="example.com", country_code="GB")
        CompanyAlias.objects.create(company=company, alias_type=AliasType.TRADING_NAME, value="Example Trading")
        Contact.create(company.pk, "Priya Privatename", owner.pk, email="priya.private@example.com", phone="+44 7700 900123")
        Note.create(company.pk, "NOTE-BODY-wants-500-units", owner.pk)
        prompt = public_facts(company).as_prompt_block()
        for expected in ("Example Co", "Example Trading", "example.com", "GB"):
            self.assertIn(expected, prompt)
        for private in ("Priya", "Privatename", "priya.private", "7700", "NOTE-BODY", "owner-private", "Private Ownername"):
            self.assertNotIn(private, prompt)

    def test_the_facts_hold_exactly_four_named_things(self) -> None:
        company = Company.create("Example Co", User.objects.create_user("a@example.com", PASSWORD, name="A").pk)
        facts = public_facts(company)
        self.assertEqual(set(vars(facts)), {"name", "aliases", "domain", "country_code"})
        self.assertEqual(facts.as_prompt_block(), "Company name: Example Co")


class ResearchMayWriteAgainstTheDraftDictionaryTests(TestCase):
    """Owner decision (2026-11-02): research writes claims against the live DRAFT dictionary. This proves the write
    guard allows that, and still refuses what research must never write."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.user = User.objects.create_user("admin@example.com", PASSWORD, name="Admin", role=UserRole.ADMIN)
        cls.company = Company.create("Example Co", cls.user.pk)
        cls.draft = make_definition("company.status")
        cls.sales_field = make_definition("internal.opportunity_stage", owner_type=OwnerType.SALES)

    def claim(self, definition, **extra):
        source = make_source(SourceType.OFFICIAL_COMPANY)
        return EvidenceIntake.add_claim(
            company=self.company, definition=definition, value="Active", source_type=SourceType.OFFICIAL_COMPANY, source=source,
            supporting_evidence="quote", is_ai_generated=True, extracted_by="gemini:gemini-test-model", **extra,
        )

    def test_the_dictionary_row_is_draft_and_research_can_still_write_to_it(self) -> None:
        self.assertEqual(self.draft.dictionary_status, DictionaryStatus.DRAFT)
        claim = self.claim(self.draft)
        self.assertEqual((claim.is_ai_generated, claim.extracted_by, claim.verification_status), (True, "gemini:gemini-test-model", VerificationStatus.UNVERIFIED))

    def test_research_cannot_write_a_sales_owned_field(self) -> None:
        with self.assertRaises(ForbiddenError):
            self.claim(self.sales_field)

    def test_ai_is_never_a_source_type(self) -> None:
        self.assertNotIn("GEMINI", SourceType.values)
        self.assertFalse([value for value in SourceType.values if "AI" == value or "LLM" in value or "GEMINI" in value])


class CheckResearchProviderCommandTests(TestCase):
    def run_command(self, provider):
        out = io.StringIO()
        with mock.patch("tradepilot_apps.research.providers.gateway.build_provider", return_value=provider):
            call_command("check_research_provider", stdout=out)
        return out.getvalue()

    def test_a_grounded_answer_verifies_access_but_does_not_enable(self) -> None:
        text = self.run_command(FakeProvider([found("google.com", ("https://g.example", "google.com"))]))
        self.assertIn("Access verified", text)
        config = ProviderConfig.objects.get(provider_code=PROVIDER_CODE)
        self.assertTrue(config.access_verified)
        self.assertFalse(config.is_enabled)
        self.assertEqual(ProviderCallLog.objects.get().outcome, "FOUND")

    def test_an_ungrounded_or_failed_answer_fails_and_verifies_nothing(self) -> None:
        for answer in (GroundedAnswer(outcome=QueryOutcome.NO_MATCH, detail="answer has no cited page"),
                       GroundedAnswer(outcome=QueryOutcome.RATE_LIMITED, status_code=429),
                       GroundedAnswer(outcome=QueryOutcome.FOUND, text="no pages")):
            with self.subTest(outcome=answer.outcome), self.assertRaises(CommandError):
                self.run_command(FakeProvider([answer]))
            self.assertFalse(ProviderConfig.objects.filter(access_verified=True).exists())

    def test_a_search_quota_problem_is_told_apart_from_a_bad_key(self) -> None:
        limited = GroundedAnswer(outcome=QueryOutcome.RATE_LIMITED, status_code=429)
        works = FakeProvider([limited], texts=[TextAnswer(outcome=QueryOutcome.FOUND, text='{"ok": true}', model="fake-model")])
        with self.assertRaises(CommandError) as raised:
            self.run_command(works)
        self.assertIn("RATE_LIMITED", str(raised.exception))
        self.assertIn("Google Search grounding has no quota", str(raised.exception))
        self.assertIn("Cloud Billing", str(raised.exception))
        broken = FakeProvider([limited], texts=[TextAnswer(outcome=QueryOutcome.RATE_LIMITED, status_code=429)])
        with self.assertRaises(CommandError) as raised:  # plain calls fail too: the key or the whole quota is the problem
            self.run_command(broken)
        self.assertNotIn("grounding has no quota", str(raised.exception))
        self.assertFalse(ProviderConfig.objects.filter(access_verified=True).exists())

    def test_both_probe_calls_are_labelled_in_the_log(self) -> None:
        limited = GroundedAnswer(outcome=QueryOutcome.RATE_LIMITED, status_code=429)
        with self.assertRaises(CommandError):
            self.run_command(FakeProvider([limited], texts=[TextAnswer(outcome=QueryOutcome.FOUND, text="{}", model="fake-model")]))
        self.assertEqual(list(ProviderCallLog.objects.order_by("call_id").values_list("prompt_label", "kind")),
                         [("probe.grounded", "SEARCH"), ("probe.plain", "TEXT")])

    def test_without_a_key_it_says_what_to_set(self) -> None:
        values = Configurations.from_reader({"SECRET_KEY": "k" * 40}.get)
        with mock.patch("tradepilot_apps.research.providers.gateway.configurations", values), self.assertRaises(CommandError) as raised:
            call_command("check_research_provider", stdout=io.StringIO())
        self.assertIn("GEMINI_API_KEY", str(raised.exception))
