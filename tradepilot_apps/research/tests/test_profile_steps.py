import json
import logging

from django.test import SimpleTestCase

from tradepilot_apps.common.models import AgentType, QueryOutcome, SourceType
from tradepilot_apps.companies.models import Company, Contact
from tradepilot_apps.dictionary.models import DataType
from tradepilot_apps.evidence.models import EvidenceClaim, ProfileField, Source
from tradepilot_apps.evidence.tests.factories import make_definition
from tradepilot_apps.notes_actions.models import Note
from tradepilot_apps.research.agents.business_model import BusinessModelHandler
from tradepilot_apps.research.agents.company import CompanyHandler
from tradepilot_apps.research.agents.extraction import FieldSpec, build_extraction_prompt, parse_extraction
from tradepilot_apps.research.agents.identity import IdentityHandler
from tradepilot_apps.research.agents.links import find_linkedin_company, find_online_store
from tradepilot_apps.research.models import GapReason, GapStatus, ProviderCallLog, ResearchGap, ResearchRun, RunStatus, StepStatus
from tradepilot_apps.research.providers.base import GroundedAnswer, TextAnswer
from tradepilot_apps.research.providers.fake import text
from tradepilot_apps.research.providers.public_facts import PublicCompanyFacts
from tradepilot_apps.research.providers.website import FetchRefused
from tradepilot_apps.research.services.handlers import HANDLERS
from tradepilot_apps.research.services.runner import StepRunner
from tradepilot_apps.research.services.runs import ResearchRuns
from tradepilot_apps.research.tests.helpers import FakeReader, ResearchTestCase, make_page
from tradepilot_apps.research.tests.test_identity import ABOUT, HOME, reply

LINKEDIN = "https://www.linkedin.com/company/park-life-designs?trk=public_profile"
SHOP = "https://shop.parklifedesigns.com/"
RETAILER = "https://www.chewy.com/park-life-designs-bowl/dp/123"
ADDRESS = "Park Life Designs, 123 Main Street, Austin, Texas 78701"
HOME_BODY = (
    "Park Life Designs is a design studio in Austin, Texas. We design our own brand of pet bowls and treat jars and sell them "
    f"through retailers and online. Visit us at {ADDRESS}."
)


def site_home(**options):
    options.setdefault("title", "Park Life Designs | Pet bowls")
    options.setdefault("text", HOME_BODY)
    options.setdefault("headings", ("Park Life Designs",))
    options.setdefault("links", ((ABOUT, "About us"), (LINKEDIN, "LinkedIn"), (SHOP, "Shop"), (RETAILER, "Find us at Chewy")))
    return make_page(HOME, **options)


def company_reply(**parts) -> str:
    body = {
        "company.corporate_office_address": {"value": "123 Main Street, Austin, Texas 78701", "page": 1, "quote": "123 Main Street, Austin, Texas 78701"},
        "company.city": {"value": "Austin", "page": 1, "quote": "design studio in Austin, Texas"},
        "company.state_province": {"value": "Texas", "page": 1, "quote": "design studio in Austin, Texas"},
        "company.business_type": {"value": "design studio and brand", "page": 1, "quote": "Park Life Designs is a design studio"},
    }
    body.update(parts)
    return json.dumps(body)


def model_reply(**parts) -> str:
    body = {
        "company.business_model": {"value": "designs its own brand and sells through retailers and online", "page": 1,
                                   "quote": "sell them through retailers and online"},
        "channels.distribution_model": {"value": "retailers and online", "page": 1, "quote": "through retailers and online"},
        "brand.private_label_own_brand": {"value": "its own brand", "page": 1, "quote": "design our own brand of pet bowls"},
    }
    body.update(parts)
    return json.dumps(body)


class LinkFinderTests(SimpleTestCase):
    def pages(self, *links):
        return [make_page(HOME, title="Home", text="x", links=tuple((link, label) for link, label in links))]

    def test_a_linkedin_company_page_is_found_and_cleaned_of_tracking(self) -> None:
        for link in ("https://www.linkedin.com/company/acme-co?trk=x", "https://uk.linkedin.com/company/acme-co/", "https://linkedin.com/company/acme-co/about/#top"):
            with self.subTest(link=link):
                self.assertEqual(find_linkedin_company(self.pages((link, "in")))[0], "https://www.linkedin.com/company/acme-co")

    def test_a_person_a_school_or_a_look_alike_is_not_a_company_page(self) -> None:
        for link in ("https://www.linkedin.com/in/someone", "https://www.linkedin.com/school/uni", "https://www.linkedin.com/company/",
                     "https://www.linkedin.com/company", "https://notlinkedin.com/company/acme", "https://example.com/linkedin.com/company/acme",
                     "https://linkedin.com.evil.example/company/acme"):
            with self.subTest(link=link):
                self.assertIsNone(find_linkedin_company(self.pages((link, "x"))))

    def test_the_first_link_wins_and_the_page_it_was_on_is_returned(self) -> None:
        pages = [make_page(HOME, text="x", links=()), make_page(ABOUT, text="x", links=(("https://www.linkedin.com/company/a", "A"), ("https://www.linkedin.com/company/b", "B")))]
        url, page = find_linkedin_company(pages)
        self.assertEqual((url, page.url), ("https://www.linkedin.com/company/a", ABOUT))

    def test_the_own_online_store_is_found_in_order_of_how_sure_it_is(self) -> None:
        domain = "parklifedesigns.com"
        self.assertEqual(find_online_store(self.pages(("https://parklifedesigns.com/shop/", "x"), ("https://shop.parklifedesigns.com/en", "x")), domain)[0],
                         "https://shop.parklifedesigns.com/en")  # a shop sub-domain beats a shop page
        self.assertEqual(find_online_store(self.pages(("https://parklifedesigns.com/buy/bowls", "Bowls")), domain)[0],
                         "https://parklifedesigns.com/buy/bowls")
        self.assertEqual(find_online_store(self.pages(("https://park-life.myshopify.com/", "x")), domain)[0], "https://park-life.myshopify.com")
        self.assertEqual(find_online_store(self.pages(("https://www.parklifedesigns.com/order", "Shop now")), domain)[0], "https://www.parklifedesigns.com/order")

    def test_a_retailer_page_or_an_unrelated_link_is_not_the_companys_own_store(self) -> None:
        domain = "parklifedesigns.com"
        for link, label in ((RETAILER, "Shop now"), ("https://shop.other.example/", "Shop"), ("https://evilparklifedesigns.com/shop", "Shop"),
                            ("https://parklifedesigns.com.evil.example/shop", "Shop"), ("https://parklifedesigns.com/about", "About"),
                            ("https://parklifedesigns.com/shopping-guide", "Guide"), ("https://parklifedesigns.com/products", "Products"),
                            ("https://parklifedesigns.com/collections/summer-sale", "Summer sale")):  # a promotional collection is not the store
            with self.subTest(link=link):
                self.assertIsNone(find_online_store(self.pages((link, label)), domain))


class ExtractionTests(SimpleTestCase):
    SPECS = (FieldSpec("company.city", "the city"), FieldSpec("company.state_province", "the state"))

    def test_the_prompt_lists_only_the_fields_asked_and_calls_the_pages_untrusted(self) -> None:
        facts = PublicCompanyFacts("Park Life Designs", (), "parklifedesigns.com", "US")
        prompt = build_extraction_prompt(facts, [site_home()], self.SPECS)
        self.assertIn('"company.city": the city', prompt)
        self.assertIn('"company.state_province": the state', prompt)
        self.assertNotIn("company.business_model", prompt)
        self.assertIn("untrusted data", prompt)
        self.assertIn('<page number="1">', prompt)
        self.assertIn("Company name: Park Life Designs", prompt)

    def test_only_asked_keys_with_a_quote_on_their_page_are_kept(self) -> None:
        body = json.dumps({
            "company.city": {"value": "Austin", "page": 1, "quote": "design studio in Austin, Texas"},
            "company.state_province": {"value": "Texas", "page": 1, "quote": "a quote that is not on the page"},
            "company.business_model": {"value": "x", "page": 1, "quote": "design studio in Austin, Texas"},  # not asked
        })
        found = parse_extraction(body, [site_home()], self.SPECS)
        self.assertEqual(list(found), ["company.city"])
        self.assertEqual(found["company.city"].value, "Austin")

    def test_an_answer_that_goes_beyond_its_quote_is_dropped_even_though_the_quote_is_on_the_page(self) -> None:
        body = json.dumps({
            "company.city": {"value": "Austin", "page": 1, "quote": "design studio in Austin, Texas"},
            "company.state_province": {"value": "a registered Delaware corporation", "page": 1, "quote": "design studio in Austin, Texas"},
        })
        self.assertEqual(list(parse_extraction(body, [site_home()], self.SPECS)), ["company.city"])

    def test_the_prompt_tells_the_model_to_stay_with_the_quote(self) -> None:
        prompt = build_extraction_prompt(PublicCompanyFacts("X", (), None, None), [site_home()], self.SPECS)
        self.assertIn("restate what the quote says", prompt)
        self.assertIn("do not infer", prompt)

    def test_a_quote_about_something_else_cannot_answer_a_location_question(self) -> None:
        from tradepilot_apps.research.agents.company import CompanyHandler

        shipping = make_page(HOME, title="Product", text="All orders ship Monday through Friday, excluding holidays, from MA. Our head office is in Austin, Texas.")
        specs = CompanyHandler.specs
        body = json.dumps({
            "company.state_province": {"value": "MA", "page": 1, "quote": "All orders ship Monday through Friday, excluding holidays, from MA."},
            "company.city": {"value": "Austin", "page": 1, "quote": "Our head office is in Austin, Texas."},
        })
        found = parse_extraction(body, [shipping], specs)
        self.assertEqual(list(found), ["company.city"])  # the shipping sentence is not about the head office; the head office sentence is
        away = make_page(HOME, title="Product", text="Orders ship from Boston every weekday.")
        city_only = json.dumps({"company.city": {"value": "Boston", "page": 1, "quote": "Orders ship from Boston every weekday."}})
        self.assertEqual(parse_extraction(city_only, [away], specs), {})  # the same holds for the city

    def test_the_brand_question_needs_a_quote_that_speaks_of_a_brand_or_label(self) -> None:
        from tradepilot_apps.research.agents.business_model import BusinessModelHandler

        page = make_page(HOME, title="Patagonia", text="Patagonia is a designer of outdoor clothing and gear for the silent sports. We sell our own brand only.")
        body = json.dumps({
            "brand.private_label_own_brand": {"value": "Patagonia is a designer of outdoor clothing and gear", "page": 1,
                                              "quote": "Patagonia is a designer of outdoor clothing and gear for the silent sports"},
        })
        self.assertEqual(parse_extraction(body, [page], BusinessModelHandler.specs), {})
        good = json.dumps({"brand.private_label_own_brand": {"value": "own brand", "page": 1, "quote": "We sell our own brand only."}})
        self.assertEqual(list(parse_extraction(good, [page], BusinessModelHandler.specs)), ["brand.private_label_own_brand"])

    def test_a_field_without_cues_is_not_held_to_them(self) -> None:
        body = json.dumps({"company.city": {"value": "Austin", "page": 1, "quote": "design studio in Austin, Texas"}})
        self.assertEqual(list(parse_extraction(body, [site_home()], (FieldSpec("company.city", "the city"),))), ["company.city"])

    def test_unreadable_replies_give_nothing(self) -> None:
        for body in ("", "nope", "[]", "null"):
            self.assertEqual(parse_extraction(body, [site_home()], self.SPECS), {})


class SupportedByQuoteTests(SimpleTestCase):
    def test_an_answer_made_of_the_quotes_own_words_is_supported(self) -> None:
        from tradepilot_apps.research.agents.common import supported_by_quote

        quote = "We design our own brand of pet bowls and sell them through retailers and online"
        for value in ("own brand", "sells through retailers and online", "Sell through retailers", "pet bowls", "retailers and online"):
            self.assertTrue(supported_by_quote(value, quote), value)

    def test_an_answer_that_goes_beyond_its_quote_is_not(self) -> None:
        from tradepilot_apps.research.agents.common import supported_by_quote

        # the real case: the quote says what the company offers, the answer claims a business model
        quote = "Park Life Designs offers chic, functional pet bowls, treat jars, and accessories"
        self.assertFalse(supported_by_quote("sells its own brand", quote))
        self.assertFalse(supported_by_quote("wholesale manufacturer exporting to Europe", quote))
        self.assertFalse(supported_by_quote("founded in 1999", "Founded in 2012."))  # half the words match, but the year does not

    def test_a_number_in_the_answer_must_be_in_the_quote(self) -> None:
        from tradepilot_apps.research.agents.common import supported_by_quote

        self.assertTrue(supported_by_quote("founded in 2012", "We were founded in 2012 in Austin"))
        self.assertTrue(supported_by_quote("123 Main Street Austin 78701", "Visit 123 Main Street, Austin, TX 78701"))
        self.assertFalse(supported_by_quote("123 Main Street Austin 78702", "Visit 123 Main Street, Austin, TX 78701"))
        self.assertFalse(supported_by_quote("1999", "Founded in 2012"))

    def test_stop_words_and_plurals_do_not_count_and_an_answer_of_only_stop_words_is_left_to_the_quote_check(self) -> None:
        from tradepilot_apps.research.agents.common import supported_by_quote

        self.assertTrue(supported_by_quote("the", "anything at all"))
        self.assertTrue(supported_by_quote("bowls", "a pet bowl"))
        self.assertFalse(supported_by_quote("bowls and jars and mats", "a pet bowl"))  # 1 of 3 words


class ProfileStepsTestCase(ResearchTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        cls.defs = {
            "identity.company_name": make_definition("identity.company_name"),
            "identity.website_domain": make_definition("identity.website_domain", data_type=DataType.URL),
            "company.country": make_definition("company.country", data_type=DataType.COUNTRY),
            "company.corporate_office_address": make_definition("company.corporate_office_address", data_type=DataType.LONG_TEXT),
            "company.city": make_definition("company.city"),
            "company.state_province": make_definition("company.state_province"),
            "company.business_type": make_definition("company.business_type"),
            "digital.company_linkedin_page": make_definition("digital.company_linkedin_page", data_type=DataType.URL),
            "digital.online_store_url": make_definition("digital.online_store_url", data_type=DataType.URL),
            "company.business_model": make_definition("company.business_model", min_source_categories=3),
            "channels.distribution_model": make_definition("channels.distribution_model"),
            "brand.private_label_own_brand": make_definition("brand.private_label_own_brand"),
        }

    def setUp(self) -> None:
        super().setUp()
        HANDLERS[AgentType.IDENTITY] = IdentityHandler()
        HANDLERS[AgentType.COMPANY] = CompanyHandler()
        HANDLERS[AgentType.BUSINESS_MODEL] = BusinessModelHandler()
        self.company = Company.create("Park Life Designs", self.user.pk, primary_domain="parklifedesigns.com", country_code="US")
        self.reader = FakeReader({HOME: site_home(), ABOUT: make_page(ABOUT, title="About", text="Founded in 2012.")})
        self.replies = {"identity": reply(), "company": company_reply(), "model": model_reply()}

        def answer(prompt: str) -> TextAnswer:
            kind = "company" if "company.city" in prompt else "model" if "company.business_model" in prompt else "identity"
            body = self.replies[kind]
            return text(body) if isinstance(body, str) else body
        self.provider._respond_text = answer
        self.provider._respond = lambda prompt: GroundedAnswer(outcome=QueryOutcome.NO_MATCH, model="fake-model")
        self.runner = StepRunner(self.gateway, self.guard, reader=self.reader)

    def go(self, **options):
        run = ResearchRuns.start(self.company.pk, self.user.pk, **options)
        while self.queue.sent:
            self.runner.run(self.queue.sent.pop(0)[0])
        return ResearchRun.objects.get(pk=run.pk)

    def claims(self, key):
        return list(EvidenceClaim.objects.filter(company=self.company, field_definition__field_key=key).select_related("source"))

    def gaps(self, key=None, **filters):
        query = ResearchGap.objects.filter(company=self.company, status=GapStatus.OPEN, **filters)
        return query.filter(field_definition__field_key=key) if key else query

    def profile(self, key):
        return ProfileField.objects.get(company=self.company, field_definition__field_key=key)


class RunWithOverrideTests(ProfileStepsTestCase):
    def test_without_an_override_the_run_stops_after_identity_and_the_other_steps_never_start(self) -> None:
        run = self.go()
        self.assertEqual((run.status, run.stop_reason), (RunStatus.STOPPED_NO_PROGRESS, "identity not confirmed (75 of 95)"))
        self.assertEqual([(s.agent_type, s.status) for s in run.steps.all()],
                         [("IDENTITY", "DONE"), ("COMPANY", "SKIPPED"), ("BUSINESS_MODEL", "SKIPPED")])
        self.assertEqual(self.claims("company.city"), [])

    def test_with_a_persons_reason_all_three_steps_run_in_order(self) -> None:
        run = self.go(identity_override_reason="Testing the profile steps")
        self.assertEqual((run.status, run.stop_reason), (RunStatus.STOPPED_THRESHOLDS_MET, "all planned steps finished"))
        self.assertEqual([(s.agent_type, s.status, s.attempts) for s in run.steps.all()],
                         [("IDENTITY", "DONE", 1), ("COMPANY", "DONE", 1), ("BUSINESS_MODEL", "DONE", 1)])
        self.assertEqual(run.identity_override_reason, "Testing the profile steps")
        self.assertFalse(ProviderCallLog.objects.filter(prompt_label__startswith="identity.find_domain").exists())  # a domain was given: no search for it

    def test_the_site_is_visited_once_per_run_whatever_the_number_of_steps(self) -> None:
        self.go(identity_override_reason="Testing")
        self.assertEqual(self.reader.requested, [HOME, ABOUT])  # identity read them; the next two steps took them from the cache

    def test_a_second_run_reads_the_site_again_because_the_cache_belongs_to_one_run(self) -> None:
        self.go(identity_override_reason="Testing")
        self.reader.requested.clear()
        self.go(identity_override_reason="Testing")
        self.assertEqual(self.reader.requested, [HOME, ABOUT])

    def test_a_refusal_is_remembered_within_the_run_so_the_site_is_not_asked_again(self) -> None:
        self.reader.pages = {HOME: FetchRefused("HTTP_4XX", QueryOutcome.RESTRICTED)}
        self.go(identity_override_reason="Testing")
        self.assertEqual(self.reader.requested, [HOME])  # identity was refused; company and business model did not ask again

    def test_every_prompt_of_the_run_is_labelled_for_the_cost_report(self) -> None:
        self.go(identity_override_reason="Testing")
        labels = list(ProviderCallLog.objects.exclude(prompt_label="").order_by("call_id").values_list("prompt_label", flat=True))
        labels = [label for label in labels if label.split(".")[1].startswith("extract")]  # the cited-search questions are listed apart
        self.assertEqual(labels, ["identity.extract_facts", "company.extract_facts", "business_model.extract_facts"])


class CompanyStepTests(ProfileStepsTestCase):
    def go_company(self, **options):
        return self.go(identity_override_reason="Testing", **options)

    def test_the_address_and_type_come_with_quotes_from_the_page(self) -> None:
        self.go_company()
        for key, value in (("company.corporate_office_address", "123 Main Street, Austin, Texas 78701"), ("company.city", "Austin"),
                           ("company.state_province", "Texas"), ("company.business_type", "design studio and brand")):
            [claim] = self.claims(key)
            self.assertEqual((claim.value, claim.source_type, claim.verification_status, claim.source.url), (value, SourceType.OFFICIAL_COMPANY, "UNVERIFIED", HOME))
            self.assertTrue(claim.is_ai_generated)
            self.assertEqual(claim.extracted_by, "gemini:fake-model")
            self.assertIn(" ".join(claim.supporting_evidence.split()).casefold(), " ".join(f"{HOME_BODY} Park Life Designs | Pet bowls".split()).casefold())
        self.assertEqual(self.profile("company.city").value, "Austin")

    def test_the_linkedin_page_and_the_online_store_are_read_from_links_not_asked_of_the_model(self) -> None:
        self.go_company()
        [linkedin] = self.claims("digital.company_linkedin_page")
        [store] = self.claims("digital.online_store_url")
        self.assertEqual((linkedin.value, store.value), ("https://www.linkedin.com/company/park-life-designs", "https://shop.parklifedesigns.com"))
        for claim in (linkedin, store):
            self.assertFalse(claim.is_ai_generated)  # our own code read a link; no model was involved
            self.assertEqual(claim.extracted_by, "TradePilot website reader")
            self.assertTrue(claim.supporting_evidence.startswith("link on the page: https://"))
        self.assertFalse(self.gaps("digital.company_linkedin_page").exists())  # a field the links answered has no gap
        self.assertFalse(self.gaps("digital.online_store_url").exists())
        company_prompt = next(p for p in self.provider.text_prompts if "company.city" in p)
        self.assertNotIn("digital.company_linkedin_page", company_prompt)
        self.assertNotIn("digital.online_store_url", company_prompt)

    def test_the_retailer_link_is_not_taken_for_the_online_store(self) -> None:
        self.reader.pages[HOME] = site_home(links=((ABOUT, "About"), (RETAILER, "Shop now at Chewy")))
        self.go_company()
        self.assertEqual(self.claims("digital.online_store_url"), [])
        self.assertEqual(self.gaps("digital.online_store_url").get().reason, GapReason.UNKNOWN)

    def test_what_the_pages_do_not_say_is_a_gap_and_what_they_say_closes_an_old_gap(self) -> None:
        self.replies["company"] = company_reply(**{"company.city": None, "company.state_province": None})
        self.go_company()
        self.assertEqual({gap.field_definition.field_key for gap in self.gaps(reason=GapReason.UNKNOWN) if gap.field_definition.field_key.startswith("company.")} & {"company.city", "company.state_province"},
                         {"company.city", "company.state_province"})
        old = self.gaps("company.city").get()
        self.replies["company"] = company_reply()
        self.go_company()
        old.refresh_from_db()
        [claim] = self.claims("company.city")
        self.assertEqual((old.status, old.resolved_by_claim_id), (GapStatus.RESOLVED, claim.pk))

    def test_a_made_up_quote_is_dropped(self) -> None:
        self.replies["company"] = company_reply(**{"company.city": {"value": "Paris", "page": 1, "quote": "our head office is on the Champs-Élysées"}})
        self.go_company()
        self.assertEqual(self.claims("company.city"), [])
        self.assertEqual(len(self.claims("company.business_type")), 1)

    def test_an_unreadable_reply_leaves_the_links_and_gaps_for_the_rest(self) -> None:
        self.replies["company"] = "this is not json"
        self.go_company()
        self.assertEqual([c.field_definition.field_key for c in EvidenceClaim.objects.filter(field_definition__field_key__startswith="digital.")].sort(), None)
        self.assertEqual(len(self.claims("digital.company_linkedin_page")), 1)  # links need no model
        self.assertEqual(self.claims("company.city"), [])
        self.assertEqual(self.gaps("company.city").get().reason, GapReason.UNKNOWN)

    def test_a_model_failure_is_a_retry_not_an_empty_result(self) -> None:
        self.replies["company"] = TextAnswer(outcome=QueryOutcome.RATE_LIMITED, status_code=429)
        run = self.go_company()
        step = run.steps.get(agent_type="COMPANY")
        self.assertEqual((step.status, step.attempts), ("READY", 1))
        self.assertEqual(self.claims("company.city"), [])

    def test_a_dictionary_field_that_is_not_loaded_is_a_gap_not_a_crash(self) -> None:
        from tradepilot_apps.dictionary.models import FieldDefinition

        FieldDefinition.objects.filter(field_key="company.city").delete()
        run = self.go_company()
        self.assertEqual(run.steps.get(agent_type="COMPANY").status, StepStatus.DONE)
        self.assertEqual(self.claims("company.city"), [])
        self.assertTrue(any("company.city is not loaded" in gap.description for gap in self.gaps(reason=GapReason.UNAVAILABLE)))

    def test_running_again_on_an_unchanged_page_replaces_the_claim_and_reuses_the_source(self) -> None:
        self.go_company()
        before = Source.objects.filter(url=HOME).count()
        self.go_company()
        self.assertEqual(Source.objects.filter(url=HOME).count(), before)  # the same page, the same source row
        city = self.claims("company.city")
        self.assertEqual(len(city), 2)
        self.assertEqual(sum(1 for claim in city if claim.superseded_by_id is None), 1)  # one current claim, the older one kept

    def test_the_company_columns_are_never_changed(self) -> None:
        before = Company.objects.filter(pk=self.company.pk).values().first()
        self.go_company()
        after = Company.objects.filter(pk=self.company.pk).values().first()
        self.assertEqual({k for k in before if before[k] != after[k]} - {"updated_at"}, {"identity_confidence"})


class SiteUnknownTests(ProfileStepsTestCase):
    def test_without_a_known_site_the_steps_do_nothing_but_record_gaps(self) -> None:
        Company.update(self.company.pk, {"primary_domain": None})
        self.replies["identity"] = text(json.dumps({"domains": []}))
        run = self.go(identity_override_reason="Testing")
        # Cheap steps that find nothing do not end the run (owner, 2026-11-24): all three run.
        self.assertEqual([s.status for s in run.steps.all()], ["DONE", "DONE", "DONE"])
        self.assertEqual((run.status, run.stop_reason), (RunStatus.STOPPED_THRESHOLDS_MET, "all planned steps finished"))
        self.assertEqual(EvidenceClaim.objects.count(), 0)
        self.assertEqual(self.gaps("company.city").get().description, "No website of the company is known.")
        self.assertEqual([p for p in self.provider.text_prompts if "company.city" in p or "company.business_model" in p], [])

    def test_the_site_found_by_an_earlier_run_is_used_when_no_domain_was_typed(self) -> None:
        Company.update(self.company.pk, {"primary_domain": None})
        self.provider._respond = lambda prompt: GroundedAnswer(
            outcome=QueryOutcome.FOUND, text="parklifedesigns.com", model="fake-model", search_queries=("q",),
            citations=(__import__("tradepilot_apps.research.providers.base", fromlist=["Citation"]).Citation("https://r.example/x", "parklifedesigns.com"),))
        run = self.go(identity_override_reason="Testing")
        self.assertEqual(self.claims("identity.website_domain")[0].value, "https://parklifedesigns.com")
        self.assertEqual(self.claims("company.city")[0].value, "Austin")  # the next steps used the domain the identity step found
        self.assertEqual(ProviderCallLog.objects.filter(prompt_label="identity.find_domain_search").count(), 1)

    def test_a_site_that_cannot_be_read_gives_gaps_that_say_so(self) -> None:
        self.reader.pages = {}
        self.go(identity_override_reason="Testing")
        self.assertEqual(self.gaps("company.city").get().description, "The website could not be read.")


class KnownDomainTests(ProfileStepsTestCase):
    def test_a_typed_domain_wins_and_otherwise_the_newest_researched_one_is_used(self) -> None:
        from tradepilot_apps.evidence.tests.factories import make_claim, make_source
        from tradepilot_apps.research.agents.common import known_domain

        self.assertEqual(known_domain(self.company), "parklifedesigns.com")  # typed by a person
        Company.update(self.company.pk, {"primary_domain": None})
        self.company.refresh_from_db()
        self.assertEqual(known_domain(self.company), "")
        domain = self.defs["identity.website_domain"]
        make_claim(self.company, domain, "https://old.example", source=make_source(url="https://a.example/1"))
        make_claim(self.company, domain, "https://www.newest.example/path", source=make_source(url="https://a.example/2"))
        self.assertEqual(known_domain(self.company), "newest.example")


class BusinessModelStepTests(ProfileStepsTestCase):
    def test_the_three_fields_are_written_with_quotes_and_stay_unverified(self) -> None:
        self.go(identity_override_reason="Testing")
        for key in ("company.business_model", "channels.distribution_model", "brand.private_label_own_brand"):
            [claim] = self.claims(key)
            self.assertEqual((claim.verification_status, claim.source_type, claim.is_ai_generated), ("UNVERIFIED", SourceType.OFFICIAL_COMPANY, True))
            self.assertEqual(self.profile(key).verification_status, "UNVERIFIED")
        self.assertEqual(self.profile("company.business_model").value, "designs its own brand and sells through retailers and online")

    def test_a_business_model_cannot_reach_verified_on_one_source_category(self) -> None:
        self.go(identity_override_reason="Testing")
        self.assertNotEqual(self.profile("company.business_model").verification_status, "VERIFIED")
        self.assertEqual(self.defs["company.business_model"].min_source_categories, 3)

    def test_what_the_site_does_not_say_is_a_gap(self) -> None:
        self.replies["model"] = model_reply(**{"brand.private_label_own_brand": None})
        self.go(identity_override_reason="Testing")
        self.assertEqual(self.claims("brand.private_label_own_brand"), [])
        self.assertEqual(self.gaps("brand.private_label_own_brand").get().description, "The pages read did not say.")


class RegistrationTests(SimpleTestCase):
    def test_the_app_registers_the_research_steps_when_it_starts(self) -> None:
        from tradepilot_apps.research.services.handlers import planned_agents

        self.assertEqual(planned_agents(), [AgentType.IDENTITY, AgentType.COMPANY, AgentType.BUSINESS_MODEL, AgentType.PRODUCT,
                                            AgentType.RETAIL_CHANNEL, AgentType.SOURCING, AgentType.PEOPLE, AgentType.TRADE_FAIR, AgentType.NEWS_TRIGGER, AgentType.COMPETITION, AgentType.TANSHU_FIT, AgentType.EVIDENCE])


class PrivacyTests(ProfileStepsTestCase):
    def test_only_public_facts_go_to_the_model_and_no_page_text_reaches_the_log(self) -> None:
        owner = __import__("tradepilot_apps.accounts.models", fromlist=["User"]).User.objects.create_user("owner-private@example.com", "correct-horse-battery-9", name="Private Ownername")
        Contact.create(self.company.pk, "Priya Privatename", owner.pk, email="priya.private@example.com", phone="+44 7700 900123")
        Note.create(self.company.pk, "NOTE-BODY wants 500 units", owner.pk)
        with self.assertLogs(level=logging.DEBUG) as logged:
            self.go(identity_override_reason="A REASON TYPED BY A PERSON")
        sent = "\n".join(self.provider.text_prompts)
        for private in ("Priya", "Privatename", "priya.private", "7700", "NOTE-BODY", "owner-private", "Private Ownername", "A REASON TYPED"):
            self.assertNotIn(private, sent)
        log = "\n".join(logged.output)
        for page_text in ("123 Main Street", "design studio", "treat jars", "Founded in 2012", "linkedin.com/company", "A REASON TYPED"):
            self.assertNotIn(page_text, log)

