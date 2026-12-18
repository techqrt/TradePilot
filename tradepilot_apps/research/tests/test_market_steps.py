import json
import logging
from types import SimpleNamespace

from django.test import SimpleTestCase

from tradepilot_apps.common.countries import country_code
from tradepilot_apps.common.models import AgentType, EvidenceScope, QueryOutcome, SourceType
from tradepilot_apps.companies.models import Company, CompanyRelationship, Contact
from tradepilot_apps.dictionary.models import Cardinality, DataType
from tradepilot_apps.evidence.models import EvidenceClaim
from tradepilot_apps.evidence.tests.factories import make_definition
from tradepilot_apps.notes_actions.models import Note
from tradepilot_apps.research.agents.extraction import FieldSpec, build_extraction_prompt, parse_list_extraction
from tradepilot_apps.research.agents.product import ProductHandler, product_category
from tradepilot_apps.research.agents.retail_channel import RetailChannelHandler, build_retail_prompt, label_matches_name, parse_sellers
from tradepilot_apps.research.agents.sourcing import SourcingHandler
from tradepilot_apps.research.models import GapReason, ProviderCallLog, ResearchRun, RunStatus
from tradepilot_apps.research.providers.base import Citation, GroundedAnswer, Support
from tradepilot_apps.research.providers.fake import found, text
from tradepilot_apps.research.providers.gemini import GeminiProvider
from tradepilot_apps.research.providers.public_facts import PublicCompanyFacts
from tradepilot_apps.research.services.handlers import HANDLERS
from tradepilot_apps.research.tests.helpers import make_page
from tradepilot_apps.research.tests.test_profile_steps import (
    ProfileStepsTestCase, company_reply, model_reply, site_home,
)
from tradepilot_apps.research.tests.test_providers import ClientStub, candidate, response
from tradepilot_apps.research.tests.test_identity import HOME

MADE = "Our pet bowls are made in China and Vietnam and sourced from India."
CHEWY = "https://redirect.example/chewy"
WALMART = "https://redirect.example/walmart"
FAIRE = "https://redirect.example/faire"
OWN = "https://redirect.example/own"
STORES = "https://redirect.example/other"


def answer(*lines, pages=(("chewy.com", CHEWY), ("walmart.com", WALMART), ("faire.com", FAIRE), ("parklifedesigns.com", OWN), ("example.org", STORES))):
    """A grounded answer: one support per line, each tied to the cited page with the matching number."""
    citations = tuple(Citation(url, domain) for domain, url in pages)
    supports = tuple(Support(line, (index,)) for line, index in lines)
    return GroundedAnswer(outcome=QueryOutcome.FOUND, text="\n".join(line for line, _ in lines), citations=citations, supports=supports,
                          search_queries=("q",), model="fake-model", tokens_in=70, tokens_out=30)


class CountryTests(SimpleTestCase):
    def test_names_as_written_give_codes(self) -> None:
        for name, code in (("China", "CN"), (" china ", "CN"), ("USA", "US"), ("United States", "US"), ("U.S.A.", "US"), ("Türkiye", "TR"),
                           ("viet nam", "VN"), ("The Netherlands", "NL"), ("UK", "GB"), ("India,", "IN")):
            self.assertEqual(country_code(name), code, name)

    def test_an_unknown_name_is_not_guessed(self) -> None:
        for name in ("Atlantis", "", "Chinaland", "the moon", "Asia", "Europe"):
            self.assertIsNone(country_code(name), name)


class ProviderSupportTests(SimpleTestCase):
    def provider(self, chunks, supports):
        metadata = SimpleNamespace(
            grounding_chunks=[SimpleNamespace(web=SimpleNamespace(uri=uri, title=title)) for uri, title in chunks], web_search_queries=["q"],
            grounding_supports=[SimpleNamespace(segment=SimpleNamespace(text=text_), grounding_chunk_indices=indexes) for text_, indexes in supports],
        )
        result = response(SimpleNamespace(content=SimpleNamespace(parts=[SimpleNamespace(text="Chewy: online")]), grounding_metadata=metadata))
        return GeminiProvider(api_key="k", model="gemini-test-model", client=ClientStub(result))

    def test_each_line_is_tied_to_the_page_google_cites_for_it(self) -> None:
        provider = self.provider([("https://g/1", "chewy.com"), ("https://g/2", "walmart.com")], [("Chewy: online", [0]), ("Walmart: online", [1])])
        answer_ = provider.search("q")
        self.assertEqual([(s.text, [answer_.citations[i].domain for i in s.citations]) for s in answer_.supports],
                         [("Chewy: online", ["chewy.com"]), ("Walmart: online", ["walmart.com"])])

    def test_the_tie_survives_a_page_that_is_cited_twice(self) -> None:
        provider = self.provider([("https://g/1", "chewy.com"), ("https://g/1", "chewy.com"), ("https://g/2", "walmart.com")],
                                 [("Walmart: online", [2]), ("Chewy: online", [1])])
        answer_ = provider.search("q")
        self.assertEqual(len(answer_.citations), 2)  # the repeat was folded away
        self.assertEqual([[answer_.citations[i].domain for i in s.citations] for s in answer_.supports], [["walmart.com"], ["chewy.com"]])

    def test_empty_unknown_or_unsupported_pieces_are_left_out(self) -> None:
        provider = self.provider([("https://g/1", "chewy.com")], [("", [0]), ("   ", [0]), ("Chewy: online", []), ("Chewy: online", [5]), ("Chewy: online", [0])])
        self.assertEqual([s.text for s in provider.search("q").supports], ["Chewy: online"])

    def test_an_answer_with_no_support_data_has_none(self) -> None:
        provider, _ = (GeminiProvider(api_key="k", model="m", client=ClientStub(response(candidate()))), None)
        self.assertEqual(provider.search("q").supports, ())


class ProductCategoryTests(SimpleTestCase):
    """Real run, 2026-11-24 (Patagonia home page): customer groups and menu pages were stored as product categories."""

    def test_customer_groups_and_menu_pages_are_not_product_categories(self) -> None:
        for label in ("Women's", "Men's", "Kids'", "Gift Guide", "Activism", "Sports", "New Arrivals", "Sale", "Shop All", "Boys & Girls", "Baby", "Gifts",
                      "Cats Only", "Dogs", "Pets", "For Dogs"):
            self.assertIsNone(product_category(label), label)

    def test_a_label_with_a_word_that_names_a_product_is_kept_as_written(self) -> None:
        for label in ("Packs & Gear", "Food & Beer", "Used Clothing", "Men's Jackets", "Pet Bowls", "Kids' Shoes", "Gift Cards", "Toy Baskets", "Dog Beds", "Pet Products", "Cat Trees"):
            self.assertEqual(product_category(label), label)

    def test_the_possessive_mark_and_case_do_not_matter(self) -> None:
        self.assertIsNone(product_category("WOMEN’S".replace("’", "'")))
        self.assertIsNone(product_category("men"))

    def test_the_product_step_applies_it_to_the_list_but_not_the_other_field(self) -> None:
        from tradepilot_apps.research.agents.product import ProductHandler as Handler

        spec = {s.key: s for s in Handler.specs}["product.product_categories"]
        self.assertIs(spec.transform, product_category)
        body = json.dumps({"product.product_categories": {"value": ["Women's", "Men's", "Packs & Gear", "Gift Guide", "Food & Beer"], "page": 1,
                                                          "quote": "Women's Men's Kids' Packs & Gear Gift Guide Food & Beer"}})
        pages = [make_page(HOME, title="Home", text="Women's Men's Kids' Packs & Gear Gift Guide Food & Beer collection of shop items", links=())]
        got = parse_list_extraction(body, pages, (spec,))
        self.assertEqual([f.value for f in got["product.product_categories"]], ["Packs & Gear", "Food & Beer"])


class ListExtractionTests(SimpleTestCase):
    SPECS = (FieldSpec("sourcing.sourcing_countries", "countries", kind="list", transform=country_code, cues=("made in", "sourced from")),
             FieldSpec("product.product_categories", "categories", kind="list"))

    def pages(self):
        return [make_page(HOME, title="Home", text=f"{MADE} Cats Only Pet Bowls Placemats Toy Baskets Treat Jars.", links=())]

    def body(self, **parts):
        data = {
            "sourcing.sourcing_countries": {"value": ["China", "Vietnam", "India"], "page": 1, "quote": MADE},
            "product.product_categories": {"value": ["Pet Bowls", "Placemats", "Toy Baskets", "Treat Jars"], "page": 1,
                                           "quote": "Cats Only Pet Bowls Placemats Toy Baskets Treat Jars"},
        }
        data.update(parts)
        return json.dumps(data)

    def test_every_item_is_kept_when_the_quote_says_it_and_names_become_codes(self) -> None:
        found_ = parse_list_extraction(self.body(), self.pages(), self.SPECS)
        self.assertEqual([f.value for f in found_["sourcing.sourcing_countries"]], ["CN", "VN", "IN"])
        self.assertEqual([f.value for f in found_["product.product_categories"]], ["Pet Bowls", "Placemats", "Toy Baskets", "Treat Jars"])
        self.assertEqual(found_["sourcing.sourcing_countries"][0].quote, MADE)

    def test_an_item_the_quote_does_not_contain_is_dropped_but_the_others_stay(self) -> None:
        body = self.body(**{"sourcing.sourcing_countries": {"value": ["China", "Brazil"], "page": 1, "quote": MADE}})
        self.assertEqual([f.value for f in parse_list_extraction(body, self.pages(), self.SPECS)["sourcing.sourcing_countries"]], ["CN"])

    def test_a_country_that_is_not_in_the_list_is_dropped_even_if_the_quote_has_it(self) -> None:
        pages = [make_page(HOME, title="Home", text="Made in Atlantis and China.", links=())]
        body = json.dumps({"sourcing.sourcing_countries": {"value": ["Atlantis", "China"], "page": 1, "quote": "Made in Atlantis and China."}})
        self.assertEqual([f.value for f in parse_list_extraction(body, pages, self.SPECS)["sourcing.sourcing_countries"]], ["CN"])

    def test_a_quote_without_a_cue_word_gives_no_item(self) -> None:
        pages = [make_page(HOME, title="Home", text="We love China and Vietnam.", links=())]
        body = json.dumps({"sourcing.sourcing_countries": {"value": ["China"], "page": 1, "quote": "We love China and Vietnam."}})
        self.assertEqual(parse_list_extraction(body, pages, self.SPECS), {})

    def test_a_made_up_quote_gives_nothing(self) -> None:
        body = self.body(**{"sourcing.sourcing_countries": {"value": ["China"], "page": 1, "quote": "Made in China by happy elves every day"}})
        self.assertNotIn("sourcing.sourcing_countries", parse_list_extraction(body, self.pages(), self.SPECS))

    def test_repeats_are_folded(self) -> None:
        body = self.body(**{"product.product_categories": {"value": ["Pet Bowls", "pet bowls", "Placemats"], "page": 1,
                                                            "quote": "Cats Only Pet Bowls Placemats Toy Baskets Treat Jars"}})
        self.assertEqual([f.value for f in parse_list_extraction(body, self.pages(), self.SPECS)["product.product_categories"]], ["Pet Bowls", "Placemats"])

    def test_the_list_is_capped_at_twelve_items(self) -> None:
        words = [f"item{chr(97 + n)}" for n in range(20)]  # itema ... itemt: twenty distinct words that are all in the quote
        page = make_page(HOME, title="Home", text=" ".join(words), links=())
        body = json.dumps({"product.product_categories": {"value": words, "page": 1, "quote": " ".join(words)}})
        self.assertEqual(len(parse_list_extraction(body, [page], self.SPECS)["product.product_categories"]), 12)

    def test_a_value_that_is_not_a_list_or_not_text_is_ignored(self) -> None:
        for value in ("China", {"a": 1}, 5, None, [1, 2], [None], [""], []):
            body = self.body(**{"sourcing.sourcing_countries": {"value": value, "page": 1, "quote": MADE}})
            self.assertNotIn("sourcing.sourcing_countries", parse_list_extraction(body, self.pages(), self.SPECS), value)

    def test_the_prompt_says_which_keys_are_lists(self) -> None:
        prompt = build_extraction_prompt(PublicCompanyFacts("X", (), None, None), self.pages(), self.SPECS)
        self.assertEqual(prompt.count("a list: value is a JSON array"), 2)


class SellerParsingTests(SimpleTestCase):
    def test_a_line_tied_to_that_retailers_own_page_is_a_seller(self) -> None:
        sellers = parse_sellers(answer(("Chewy: online", 0), ("Walmart: online and in stores", 1)), "parklifedesigns.com")
        self.assertEqual([(s.name, s.where, s.citation.domain) for s in sellers],
                         [("Chewy", "online", "chewy.com"), ("Walmart", "online and in stores", "walmart.com")])
        self.assertEqual(sellers[0].line, "Chewy: online")

    def test_a_line_tied_to_another_sites_page_is_not_evidence(self) -> None:
        self.assertEqual(parse_sellers(answer(("Chewy: online", 4)), "parklifedesigns.com"), [])  # supported only by example.org

    def test_the_companys_own_site_is_not_a_retailer(self) -> None:
        self.assertEqual(parse_sellers(answer(("Park Life Designs: online", 3)), "parklifedesigns.com"), [])
        self.assertEqual(parse_sellers(answer(("parklifedesigns: online", 3)), "www.parklifedesigns.com"), [])

    def test_lines_without_a_colon_a_name_or_with_a_link_are_skipped(self) -> None:
        lines = (("Chewy sells it", 0), (": online", 0), ("x: online", 0), ("https://chewy.com: online", 0), ("Chewy: online", 0))
        self.assertEqual([s.name for s in parse_sellers(answer(*lines), "parklifedesigns.com")], ["Chewy"])

    def test_a_name_that_is_really_a_sentence_is_not_a_retailer(self) -> None:
        long_name = "Chewy has been selling pet supplies online for many years and many customers love shopping there"
        self.assertEqual(parse_sellers(answer((f"{long_name}: online", 0)), "x.com"), [])  # over 60 characters, though it contains "chewy"

    def test_bullets_and_repeats_are_cleaned(self) -> None:
        sellers = parse_sellers(answer(("* Chewy: online", 0), ("- chewy : online", 0)), "x.com")
        self.assertEqual([s.name for s in sellers], ["Chewy"])

    def test_a_support_with_several_lines_is_read_line_by_line(self) -> None:
        both = GroundedAnswer(outcome=QueryOutcome.FOUND, text="x", citations=(Citation(CHEWY, "chewy.com"), Citation(WALMART, "walmart.com")),
                              supports=(Support("Chewy: online\nWalmart: online", (0, 1)),))
        self.assertEqual([s.citation.domain for s in parse_sellers(both, "x.com")], ["chewy.com", "walmart.com"])

    def test_at_most_twelve_sellers(self) -> None:
        pages = tuple((f"shop{n}.com", f"https://r.example/{n}") for n in range(20))
        lines = tuple((f"Shop{n}: online", n) for n in range(20))
        self.assertEqual(len(parse_sellers(answer(*lines, pages=pages), "x.com")), 12)

    def test_the_name_must_match_the_cited_site(self) -> None:
        for domain, name, expected in (("chewy.com", "Chewy", True), ("everythingbutthedog.net", "Everything But The Dog", True),
                                       ("walmart.com", "Wal-Mart", True), ("chewy.com", "Wayfair", False), ("ab.com", "AB", False),
                                       ("target.com", "Targetted Ads Ltd", True), ("", "Chewy", False)):
            self.assertEqual(label_matches_name(domain, name), expected, (domain, name))

    def test_the_prompt_asks_for_lines_and_not_the_own_site_and_holds_only_public_facts(self) -> None:
        prompt = build_retail_prompt(PublicCompanyFacts("Park Life Designs", ("PLD",), "parklifedesigns.com", "US"))
        for expected in ("Park Life Designs (parklifedesigns.com, also known as PLD)", "`online and in stores`", "Do not list the company's own website"):
            self.assertIn(expected, prompt)
        self.assertTrue(prompt.startswith("Which retailers or marketplaces sell"))  # a question first: a command-style prompt made the model skip the search
        self.assertNotIn("ONE short line", prompt)


class MarketTestCase(ProfileStepsTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        many = {"data_type": DataType.LIST, "cardinality": Cardinality.MANY}
        cls.defs.update({
            "product.primary_product_category": make_definition("product.primary_product_category"),
            "product.product_categories": make_definition("product.product_categories", **many),
            "channels.key_retail_customers": make_definition("channels.key_retail_customers", **many),
            "channels.marketplaces": make_definition("channels.marketplaces", **many),
            "channels.retail_store_presence": make_definition("channels.retail_store_presence"),
            "channels.number_of_stores": make_definition("channels.number_of_stores", data_type=DataType.NUMBER),
            "sourcing.sourcing_countries": make_definition("sourcing.sourcing_countries", **many),
            "sourcing.current_supplier_type": make_definition("sourcing.current_supplier_type", min_source_categories=3),
            "sourcing.certifications_compliance_requirements": make_definition("sourcing.certifications_compliance_requirements", **many),
        })

    def setUp(self) -> None:
        super().setUp()
        from tradepilot_apps.research.services.handlers import register

        for handler in (ProductHandler(), RetailChannelHandler(), SourcingHandler()):
            register(handler)
        self.reader.pages[HOME] = site_home(text=f"{site_home().text} {MADE} Our products are manufactured by contract manufacturers. "
                                                 "Cats Only Pet Bowls Placemats Toy Baskets Treat Jars. BPA free and OEKO-TEX certified.")
        self.replies.update({
            "product": json.dumps({
                "product.primary_product_category": {"value": "pet bowls", "page": 1, "quote": "We design our own brand of pet bowls"},
                "product.product_categories": {"value": ["Pet Bowls", "Placemats", "Toy Baskets"], "page": 1, "quote": "Cats Only Pet Bowls Placemats Toy Baskets Treat Jars"},
            }),
            "sourcing": json.dumps({
                "sourcing.sourcing_countries": {"value": ["China", "Vietnam", "India"], "page": 1, "quote": MADE},
                "sourcing.current_supplier_type": {"value": "contract manufacturers", "page": 1, "quote": "Our products are manufactured by contract manufacturers."},
                "sourcing.certifications_compliance_requirements": {"value": ["BPA free", "OEKO-TEX"], "page": 1, "quote": "BPA free and OEKO-TEX certified."},
            }),
        })

        def reply_for(prompt: str):
            kind = ("company" if "company.city" in prompt else "model" if "company.business_model" in prompt else
                    "product" if "product.product_categories" in prompt else "sourcing" if "sourcing.sourcing_countries" in prompt else "identity")
            body = self.replies[kind]
            return text(body) if isinstance(body, str) else body

        self.provider._respond_text = reply_for
        self.searched = answer(("Chewy: online", 0), ("Walmart: online and in stores", 1), ("Faire: online", 2))
        self.provider._respond = lambda prompt: self.searched

    def full_run(self):
        return self.go(identity_override_reason="Testing")


class ProductAndSourcingStepTests(MarketTestCase):
    def test_the_product_step_writes_the_category_and_one_claim_per_listed_category(self) -> None:
        self.full_run()
        self.assertEqual(self.claims("product.primary_product_category")[0].value, "pet bowls")
        self.assertEqual(sorted(c.value[0] for c in self.claims("product.product_categories")), ["Pet Bowls", "Placemats", "Toy Baskets"])
        for claim in self.claims("product.product_categories"):
            self.assertEqual((claim.source_type, claim.verification_status, claim.source.url), (SourceType.OFFICIAL_COMPANY, "UNVERIFIED", HOME))
        self.assertEqual(sorted(self.profile("product.product_categories").value), ["Pet Bowls", "Placemats", "Toy Baskets"])  # a list field is the union

    def test_sourcing_countries_are_stored_as_codes_with_the_quote_that_names_them(self) -> None:
        self.full_run()
        claims = self.claims("sourcing.sourcing_countries")
        self.assertEqual(sorted(c.value[0] for c in claims), ["CN", "IN", "VN"])
        self.assertTrue(all(c.supporting_evidence == MADE for c in claims))
        self.assertEqual(sorted(self.profile("sourcing.sourcing_countries").value), ["CN", "IN", "VN"])

    def test_supplier_type_and_certifications_come_from_quotes_with_cue_words(self) -> None:
        self.full_run()
        self.assertEqual(self.claims("sourcing.current_supplier_type")[0].value, "contract manufacturers")
        self.assertEqual(sorted(c.value[0] for c in self.claims("sourcing.certifications_compliance_requirements")), ["BPA free", "OEKO-TEX"])

    def test_a_supplier_type_cannot_reach_verified_from_one_source_category(self) -> None:
        self.full_run()
        self.assertNotEqual(self.profile("sourcing.current_supplier_type").verification_status, "VERIFIED")

    def test_what_the_site_does_not_say_about_sourcing_is_a_gap(self) -> None:
        self.reader.pages[HOME] = site_home()  # no "made in" sentence
        self.replies["sourcing"] = json.dumps({"sourcing.sourcing_countries": {"value": ["China"], "page": 1, "quote": "Visit us at the studio"}})
        self.full_run()
        self.assertEqual(self.claims("sourcing.sourcing_countries"), [])
        self.assertEqual(self.gaps("sourcing.sourcing_countries").get().description, "The pages read did not say.")

    def test_what_the_site_does_not_say_about_sourcing_comes_from_a_cited_search(self) -> None:
        self.reader.pages[HOME] = site_home()  # no sourcing sentences
        self.replies["sourcing"] = json.dumps({})
        sourcing = answer(("Made in: India", 0), ("Production: Makes its own products in its own factory", 0), ("Certifications: OEKO-TEX", 0))
        self.provider._respond = lambda prompt: sourcing if "make its products" in prompt else self.searched
        self.full_run()
        self.assertEqual([c.value for c in self.claims("sourcing.sourcing_countries")], [["IN"]])
        self.assertEqual(self.claims("sourcing.current_supplier_type")[0].value, "Makes its own products in its own factory")
        self.assertEqual([c.value for c in self.claims("sourcing.certifications_compliance_requirements")], [["OEKO-TEX"]])
        self.assertTrue(ProviderCallLog.objects.filter(prompt_label="sourcing.find_profile").exists())
        self.assertFalse(self.gaps("sourcing.sourcing_countries").exists())

    def test_the_prompts_are_labelled_for_the_cost_report(self) -> None:
        self.full_run()
        labels = list(ProviderCallLog.objects.exclude(prompt_label="").exclude(kind="FETCH").order_by("call_id").values_list("prompt_label", flat=True))
        labels = [label for label in labels if label.split(".")[1].startswith(("extract", "find_retailers"))]  # the cited-search questions are listed apart
        self.assertEqual(labels, ["identity.extract_facts", "company.extract_facts", "business_model.extract_facts", "product.extract_facts",
                                  "retail.find_retailers", "sourcing.extract_facts"])


class RetailChannelStepTests(MarketTestCase):
    def test_each_retailer_is_a_claim_whose_evidence_is_the_answer_line_and_the_page_google_cited_for_it(self) -> None:
        run = self.full_run()
        [chewy] = [c for c in self.claims("channels.key_retail_customers") if c.value == ["Chewy"]]
        self.assertEqual((chewy.source_type, chewy.source.source_type, chewy.evidence_scope), (SourceType.RETAILER_WEBSITE, SourceType.RETAILER_WEBSITE, EvidenceScope.ONLINE_LISTING))
        self.assertEqual((chewy.source.url, chewy.source.provider, chewy.source.publisher, chewy.supporting_evidence), (CHEWY, "LLM_WEB_SEARCH", "chewy.com", "Chewy: online"))
        self.assertEqual((chewy.verification_status, chewy.is_ai_generated, chewy.extracted_by), ("UNVERIFIED", True, "gemini:fake-model"))
        self.assertEqual(sorted(c.value[0] for c in self.claims("channels.key_retail_customers")), ["Chewy", "Walmart"])
        self.assertEqual(run.status, RunStatus.STOPPED_THRESHOLDS_MET)
        self.assertGreaterEqual(run.grounded_queries_used, 1)  # the retail search, and the profile questions the site left open

    def test_a_marketplace_goes_to_its_own_field_and_a_b2b_marketplace_is_a_directory(self) -> None:
        self.full_run()
        [faire] = self.claims("channels.marketplaces")
        self.assertEqual((faire.value, faire.source_type, faire.evidence_scope), (["Faire"], SourceType.B2B_DIRECTORY, EvidenceScope.ONLINE_LISTING))

    def test_an_online_listing_never_becomes_a_physical_store_claim(self) -> None:
        self.full_run()
        # Walmart's line says "online and in stores", which a listing cannot prove: no store claim, and the gaps say what is needed.
        self.assertEqual(self.claims("channels.retail_store_presence"), [])
        self.assertEqual(self.claims("channels.number_of_stores"), [])
        self.assertFalse(EvidenceClaim.objects.filter(evidence_scope=EvidenceScope.PHYSICAL_STORE).exists())
        for key in ("channels.retail_store_presence", "channels.number_of_stores"):
            gap = self.gaps(key).get()
            self.assertEqual(gap.reason, GapReason.NEEDS_VERIFICATION)
            self.assertIn("do not prove physical stores", gap.description)

    def test_the_step_never_writes_a_company_relationship(self) -> None:
        self.full_run()
        self.assertEqual(CompanyRelationship.objects.count(), 0)  # proposing partners is for a person; the claims are the evidence

    def test_a_line_with_no_page_of_that_retailer_is_dropped(self) -> None:
        self.searched = answer(("Chewy: online", 4), ("Walmart: online", 1))  # Chewy is supported only by another site's page
        self.full_run()
        self.assertEqual([c.value[0] for c in self.claims("channels.key_retail_customers")], ["Walmart"])

    def test_a_search_that_found_nothing_or_returned_no_cited_page_leaves_gaps(self) -> None:
        for given, why in ((GroundedAnswer(outcome=QueryOutcome.NO_MATCH, model="fake-model"), "The search returned no cited page."),
                           (answer(("Nothing useful", 4)), "The search found no retailer with a page of its own.")):
            with self.subTest(why=why):
                self.searched = given
                self.full_run()
                self.assertEqual(self.claims("channels.key_retail_customers"), [])
                self.assertEqual(self.gaps("channels.key_retail_customers").get().description, why)

    def test_with_no_search_left_the_step_still_ends_and_says_so(self) -> None:
        self.configure(max_grounded_calls_per_run=0)
        run = self.full_run()
        self.assertEqual(run.steps.get(agent_type="RETAIL_CHANNEL").status, "DONE")
        self.assertEqual(self.gaps("channels.key_retail_customers").get().description, "No grounded search was left in this run.")
        self.assertEqual(run.grounded_queries_used, 0)

    def test_a_failed_search_is_a_retry_not_an_empty_result(self) -> None:
        self.provider._respond = lambda prompt: (GroundedAnswer(outcome=QueryOutcome.RATE_LIMITED, status_code=429)
                                                 if "sell the products" in prompt else self.searched)
        run = self.full_run()
        step = run.steps.get(agent_type="RETAIL_CHANNEL")
        self.assertEqual((step.status, step.attempts), ("READY", 1))
        self.assertEqual(self.claims("channels.key_retail_customers"), [])

    def test_the_search_is_billed_per_search_and_labelled(self) -> None:
        from tradepilot_apps.research.services.costs import run_cost

        self.provider.model = "gemini-3.5-flash-lite"
        run = self.full_run()
        row = next(p for p in run_cost(run.pk).prompts if p.label == "retail.find_retailers")
        self.assertEqual((row.kind, row.calls, row.searches, row.cost_micros), ("SEARCH", 1, 1, 14_096))  # one search 14,000 + 70 tokens in x 0.30 + 30 out x 2.50

    def test_only_public_facts_go_to_the_search_and_no_answer_text_reaches_the_log(self) -> None:
        owner = __import__("tradepilot_apps.accounts.models", fromlist=["User"]).User.objects.create_user("owner-private@example.com", "correct-horse-battery-9", name="Private Ownername")
        Contact.create(self.company.pk, "Priya Privatename", owner.pk, email="priya.private@example.com", phone="+44 7700 900123")
        Note.create(self.company.pk, "NOTE-BODY wants 500 units", owner.pk)
        with self.assertLogs(level=logging.DEBUG) as logged:
            self.full_run()
        sent = "\n".join(self.provider.prompts)
        for private in ("Priya", "Privatename", "priya.private", "7700", "NOTE-BODY", "owner-private", "Private Ownername"):
            self.assertNotIn(private, sent)
        self.assertIn("Park Life Designs (parklifedesigns.com", sent)
        log = "\n".join(logged.output)
        for line in ("Chewy: online", "Walmart: online and in stores", "redirect.example", "made in China"):
            self.assertNotIn(line, log)

    def test_a_retailer_found_again_replaces_its_claim_and_the_source_is_reused(self) -> None:
        self.full_run()
        self.full_run()
        chewy = [c for c in self.claims("channels.key_retail_customers") if c.value == ["Chewy"]]
        self.assertEqual(sum(1 for c in chewy if c.superseded_by_id is None), 1)
        from tradepilot_apps.evidence.models import Source

        self.assertEqual(Source.objects.filter(url=CHEWY).count(), 1)
