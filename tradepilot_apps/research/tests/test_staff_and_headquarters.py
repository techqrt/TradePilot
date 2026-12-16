import io
import json
import logging
from dataclasses import replace
from unittest import mock

import httpx
from django.test import SimpleTestCase
from pypdf import PdfWriter

from tradepilot.config import configurations
from tradepilot_apps.common.models import QueryOutcome, SourceType
from tradepilot_apps.companies.models import Contact
from tradepilot_apps.evidence.models import EvidenceClaim
from tradepilot_apps.research.agents.headquarters import (
    F_ADDRESS, F_CITY, F_COUNTRY, F_LINKEDIN, F_STATE, build_headquarters_prompt, parse_headquarters, source_type_for,
)
from tradepilot_apps.research.agents.staff_lists import (
    F_STAFF, MAX_STAFF, STAFF_OUTPUT_TOKENS, build_staff_prompt, build_staff_search_prompt, email_fits_person, parse_staff, phone_digits, staff_value,
)
from tradepilot_apps.research.models import GapReason, ProviderCallLog
from tradepilot_apps.research.providers.base import GroundedAnswer
from tradepilot_apps.research.providers.public_facts import PublicCompanyFacts
from tradepilot_apps.research.providers.website import FetchRefused, WebsiteReader
from tradepilot_apps.research.tests.helpers import make_page
from tradepilot_apps.research.tests.test_market_steps import answer
from tradepilot_apps.research.tests.test_people_step import GOOD, PeopleTestCase, TEAM, people_reply
from tradepilot_apps.research.tests.test_profile_steps import ProfileStepsTestCase, site_home
from tradepilot_apps.research.tests.test_website import HTML, Site, refused_code, resolver

OWN_DOMAIN = "parklifedesigns.com"
LINK = "https://redirect.example/staff"
DOCUMENT = "https://dealer.parklifedesigns.com/files/sales-rep-contact-list"
DOC_TEXT = (
    "Sales Reps UNITED STATES Regional Sales Manager Amy Roe T: 775-870-5283 E: amy.roe@parklifedesigns.com Alaska, Oregon & Washington "
    "Sam Poe T: 530-651-4486 E: sam.poe@parklifedesigns.com Head of Sourcing Jane Roe T: 805-816-6444 E: jane.roe@parklifedesigns.com "
    "Independent agent Eli Agent T: 111-222-3333 E: eli.agent@gmail.com Neighbour test Pat Lee T: 444-555-6666 E: someone.else@parklifedesigns.com"
)
AMY = "Amy Roe T: 775-870-5283 E: amy.roe@parklifedesigns.com"


def pdf_bytes(*texts: str) -> bytes:
    """A PDF with one page per text, written by hand so the test needs no PDF-writing library."""
    count = len(texts)
    font = 3 + 2 * count  # object numbers: 1 catalog, 2 pages, then a page and its content for each text, then the font
    objects = [b"<</Type/Catalog/Pages 2 0 R>>", ("<</Type/Pages/Kids[%s]/Count %d>>" % (" ".join(f"{3 + 2 * n} 0 R" for n in range(count)), count)).encode()]
    for number, text in enumerate(texts):
        stream = f"BT /F1 12 Tf 10 50 Td ({text}) Tj ET".encode()
        objects.append(b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 600 100]/Contents %d 0 R/Resources<</Font<</F1 %d 0 R>>>>>>" % (4 + 2 * number, font))
        objects.append(b"<</Length %d>>\nstream\n" % len(stream) + stream + b"\nendstream")
    objects.append(b"<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>")
    out, offsets = io.BytesIO(), []
    out.write(b"%PDF-1.4\n")
    for number, body in enumerate(objects, start=1):
        offsets.append(out.tell())
        out.write(b"%d 0 obj\n" % number + body + b"\nendobj\n")
    start = out.tell()
    out.write(b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1))
    for offset in offsets:
        out.write(b"%010d 00000 n \n" % offset)
    out.write(b"trailer\n<</Size %d/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF" % (len(objects) + 1, start))
    return out.getvalue()


def blank_pdf(password: str | None = None) -> bytes:
    writer = PdfWriter()
    writer.add_blank_page(100, 100)
    if password:
        writer.encrypt(password)
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


class PdfFetchTests(SimpleTestCase):
    def site(self, body: bytes, content_type: str = "application/pdf"):
        return Site({"/files/list": (200, {"content-type": content_type}, body)})

    def test_a_pdf_is_read_as_text_only_when_the_caller_asks_for_it(self) -> None:
        site = self.site(pdf_bytes("Amy Roe T: 775-870-5283"))
        page = site.fetcher(max_bytes=200_000).fetch("https://example.com/files/list", allow_pdf=True)
        self.assertEqual((page.text, page.title, page.links, page.status), ("Amy Roe T: 775-870-5283", "list", (), 200))
        self.assertEqual(page.url, "https://example.com/files/list")
        self.assertEqual(refused_code(self, site.fetcher(max_bytes=200_000), "https://example.com/files/list"), "NOT_TEXT")

    def test_the_request_only_mentions_pdf_when_it_is_wanted(self) -> None:
        site = self.site(pdf_bytes("x"))
        site.fetcher(max_bytes=200_000).fetch("https://example.com/files/list", allow_pdf=True)
        site.fetcher(max_bytes=200_000)  # a page request without it
        self.assertIn("application/pdf", site.page_requests()[-1].headers["accept"])
        plain = Site()
        plain.fetcher().fetch("https://example.com/")
        self.assertNotIn("application/pdf", plain.page_requests()[-1].headers["accept"])

    def test_encrypted_empty_and_broken_files_are_refused_with_a_short_code(self) -> None:
        for body, code in ((blank_pdf("secret"), "PDF_ENCRYPTED"), (blank_pdf(), "PDF_NO_TEXT"), (b"%PDF-1.4 this is not a pdf", "PDF_UNREADABLE")):
            with self.assertRaises(FetchRefused) as raised:
                self.site(body).fetcher(max_bytes=200_000).fetch("https://example.com/files/list", allow_pdf=True)
            self.assertEqual(raised.exception.code, code)

    def test_only_the_first_forty_pages_are_read(self) -> None:
        page = self.site(pdf_bytes(*[f"Page{n:02d}" for n in range(45)])).fetcher(max_bytes=500_000).fetch("https://example.com/files/list", allow_pdf=True)
        self.assertIn("Page00", page.text)
        self.assertIn("Page39", page.text)
        self.assertNotIn("Page40", page.text)

    def test_a_pdf_over_the_size_limit_is_refused_before_it_is_read(self) -> None:
        with self.assertRaises(FetchRefused) as raised:
            self.site(pdf_bytes("x" * 50)).fetcher(max_bytes=200).fetch("https://example.com/files/list", allow_pdf=True)
        self.assertEqual(raised.exception.code, "TOO_BIG")

    def test_a_pdf_still_obeys_robots_txt_and_the_address_rules(self) -> None:
        site = Site({"/files/list": (200, {"content-type": "application/pdf"}, pdf_bytes("x"))}, robots=(200, "User-agent: *\nDisallow: /files/"))
        with self.assertRaises(FetchRefused) as raised:
            site.fetcher(max_bytes=200_000).fetch("https://example.com/files/list", allow_pdf=True)
        self.assertEqual(raised.exception.code, "ROBOTS")
        with self.assertRaises(FetchRefused) as raised:
            self.site(pdf_bytes("x")).fetcher(resolver=resolver({"internal.example": ["10.0.0.5"]})).fetch("https://internal.example/files/list", allow_pdf=True)
        self.assertEqual(raised.exception.code, "PRIVATE_ADDRESS")



class ResolveLinkTests(SimpleTestCase):
    GOOGLE = "https://vertexaisearch.cloud.google.com/grounding-api-redirect/AUZIYQabc123"

    def fetcher(self, location: str | None = DOCUMENT, status: int = 302):
        requests: list[httpx.Request] = []

        def handler(request: httpx.Request) -> httpx.Response:
            requests.append(request)
            return httpx.Response(status, headers={"location": location} if location else {}, content=b"")

        from tradepilot_apps.research.providers.website import WebsiteFetcher
        return WebsiteFetcher(user_agent="TradePilotResearch/1.0", timeout=5, max_bytes=50_000, transport=httpx.MockTransport(handler),
                              resolver=resolver({"vertexaisearch.cloud.google.com": ["142.250.80.46"]})), requests

    def test_it_returns_the_address_the_link_forwards_to_with_one_request_and_no_robots_check(self) -> None:
        fetcher, requests = self.fetcher()
        self.assertEqual(fetcher.resolve_grounding_link(self.GOOGLE), DOCUMENT)
        self.assertEqual([(r.method, r.url.path) for r in requests], [("GET", "/grounding-api-redirect/AUZIYQabc123")])  # not followed, no robots.txt

    def test_only_that_host_and_path_over_https_can_be_resolved(self) -> None:
        fetcher, requests = self.fetcher()
        for url in ("https://example.com/grounding-api-redirect/x", "https://vertexaisearch.cloud.google.com/search?q=x",
                    "http://vertexaisearch.cloud.google.com/grounding-api-redirect/x", "https://vertexaisearch.cloud.google.com.evil.example/grounding-api-redirect/x",
                    "https://vertexaisearch.cloud.google.com:8443/grounding-api-redirect/x", "ftp://vertexaisearch.cloud.google.com/grounding-api-redirect/x"):
            with self.assertRaises(FetchRefused, msg=url):
                fetcher.resolve_grounding_link(url)
        self.assertEqual(requests, [])

    def test_no_redirect_or_a_bad_target_gives_nothing(self) -> None:
        for location, status, code in ((None, 302, "NO_REDIRECT"), (DOCUMENT, 200, "NO_REDIRECT"), ("ftp://x.example/a", 302, "BAD_URL"),
                                       ("javascript:alert(1)", 302, "BAD_URL"), ("http://user:pw@x.example/", 302, "BAD_URL")):
            fetcher, _ = self.fetcher(location, status)
            with self.assertRaises(FetchRefused, msg=location) as raised:
                fetcher.resolve_grounding_link(self.GOOGLE)
            self.assertEqual(raised.exception.code, code)

    def test_a_malformed_location_is_refused_not_raised(self) -> None:
        for location in ("javascript:alert(1)", "http://[::1"):
            fetcher, _ = self.fetcher(location)
            with self.assertRaises(FetchRefused, msg=location):
                fetcher.resolve_grounding_link(self.GOOGLE)

    def test_a_relative_location_is_made_absolute(self) -> None:
        fetcher, _ = self.fetcher("/elsewhere")
        self.assertEqual(fetcher.resolve_grounding_link(self.GOOGLE), "https://vertexaisearch.cloud.google.com/elsewhere")


class MalformedRedirectTests(SimpleTestCase):
    """Found while testing the citation links: httpx raises its own error for a bad Location header, which used to escape the fetcher."""

    def test_a_page_that_redirects_somewhere_malformed_is_refused_with_a_short_code(self) -> None:
        for location in ("javascript:alert(1)", "http://[::1", "https://exa mple.com/"):
            site = Site({"/": (302, {"location": location}, b"")})
            self.assertIn(refused_code(self, site.fetcher(), "https://example.com/"), ("BAD_URL", "CONNECT", "DNS"), location)  # either way: refused, not raised


class StaffParseTests(SimpleTestCase):
    def pages(self):
        return [make_page(DOCUMENT, title="sales-rep-contact-list", text=DOC_TEXT)]

    def reply(self, *people) -> str:
        return json.dumps({"people": [{"page": 1, **person} for person in people]})

    def parse(self, *people, own=OWN_DOMAIN):
        return parse_staff(self.reply(*people), self.pages(), "Park Life Designs", own)

    AMY_ENTRY = {"name": "Amy Roe", "title": "Regional Sales Manager", "email": "amy.roe@parklifedesigns.com", "phone": "775-870-5283", "quote": AMY}

    def test_a_person_with_a_quote_a_work_email_and_a_phone_is_kept_whole(self) -> None:
        [amy] = self.parse(self.AMY_ENTRY)
        self.assertEqual((amy.name, amy.title, amy.email, amy.phone, amy.quote), ("Amy Roe", "Regional Sales Manager", "amy.roe@parklifedesigns.com", "775-870-5283", AMY))
        self.assertEqual(staff_value(amy), "Amy Roe, Regional Sales Manager | amy.roe@parklifedesigns.com | 775-870-5283")

    def test_a_quote_that_is_not_on_the_page_drops_the_person(self) -> None:
        self.assertEqual(self.parse({**self.AMY_ENTRY, "quote": "Amy Roe T: 000-000-0000 E: amy.roe@parklifedesigns.com"}), [])

    def test_the_name_must_be_in_the_quote_and_look_like_a_person(self) -> None:
        self.assertEqual(self.parse({**self.AMY_ENTRY, "name": "Amy Smith"}), [])
        self.assertEqual(self.parse({**self.AMY_ENTRY, "name": "Sales Reps", "quote": "Sales Reps UNITED STATES"}), [])
        self.assertEqual(self.parse({**self.AMY_ENTRY, "name": "Park Life Designs", "quote": "Regional Sales Manager Amy Roe"}), [])

    def test_a_quote_longer_than_one_entry_drops_the_person(self) -> None:
        """A whole page as the 'quote' could carry a neighbour's details; the entry must be short."""
        long_text = "Amy Roe T: 775-870-5283 E: amy.roe@parklifedesigns.com " + "filler words " * 60
        page = make_page(DOCUMENT, title="list", text=long_text)
        self.assertEqual(parse_staff(self.reply({**self.AMY_ENTRY, "quote": long_text.strip()}), [page], "Park Life Designs", OWN_DOMAIN), [])
        self.assertEqual(len(parse_staff(self.reply({**self.AMY_ENTRY, "quote": AMY}), [page], "Park Life Designs", OWN_DOMAIN)), 1)

    def test_an_email_that_is_not_in_the_quote_is_dropped_but_the_person_stays(self) -> None:
        [amy] = self.parse({**self.AMY_ENTRY, "email": "amy.roe@parklifedesigns.com", "quote": "Amy Roe T: 775-870-5283"})
        self.assertEqual((amy.email, amy.phone), ("", "775-870-5283"))

    def test_an_email_on_another_domain_is_dropped(self) -> None:
        [rep] = self.parse({"name": "Eli Agent", "title": "Independent agent", "email": "eli.agent@gmail.com", "phone": "111-222-3333",
                            "quote": "Eli Agent T: 111-222-3333 E: eli.agent@gmail.com"})
        self.assertEqual((rep.email, rep.phone), ("", "111-222-3333"))

    def test_a_neighbours_email_is_never_attached_to_a_person(self) -> None:
        [pat] = self.parse({"name": "Pat Lee", "title": None, "email": "someone.else@parklifedesigns.com", "phone": "444-555-6666",
                            "quote": "Pat Lee T: 444-555-6666 E: someone.else@parklifedesigns.com"})
        self.assertEqual((pat.email, pat.phone), ("", "444-555-6666"))

    def test_a_phone_that_is_not_in_the_quote_or_has_crowded_neighbours_is_dropped(self) -> None:
        [amy] = self.parse({**self.AMY_ENTRY, "phone": "775-000-0000"})
        self.assertEqual(amy.phone, "")
        crowd = ("Amy Roe T: 775-870-5283 E: amy.roe@parklifedesigns.com Alaska, Oregon & Washington Sam Poe T: 530-651-4486 "
                 "E: sam.poe@parklifedesigns.com Head of Sourcing Jane Roe T: 805-816-6444")
        [amy] = parse_staff(self.reply({**self.AMY_ENTRY, "quote": crowd}), self.pages(), "Park Life Designs", OWN_DOMAIN)
        self.assertEqual((amy.email, amy.phone), ("amy.roe@parklifedesigns.com", ""))

    def test_a_title_that_is_not_on_the_page_is_dropped_and_the_person_stays(self) -> None:
        [amy] = self.parse({**self.AMY_ENTRY, "title": "Chief Galactic Officer"})
        self.assertEqual((amy.name, amy.title), ("Amy Roe", ""))
        [amy] = self.parse({**self.AMY_ENTRY, "title": None})
        self.assertEqual(amy.title, "")

    def test_a_bare_list_without_the_wrapper_object_is_read_too(self) -> None:
        body = json.dumps([{**self.AMY_ENTRY, "page": 1}])
        self.assertEqual([p.name for p in parse_staff(body, self.pages(), "Park Life Designs", OWN_DOMAIN)], ["Amy Roe"])
        fenced = "```json\n" + body + "\n```"
        self.assertEqual([p.name for p in parse_staff(fenced, self.pages(), "Park Life Designs", OWN_DOMAIN)], ["Amy Roe"])

    def test_a_title_made_of_list_headings_or_places_is_dropped_and_the_person_stays(self) -> None:
        """Real run: the model glued 'Sales Reps UNITED STATES Hawai'i' together as a title."""
        for title in ("Sales Reps UNITED STATES", "United States Sales Manager", "Alaska, Oregon & Washington", "Contact List",
                      "Regional Sales Manager of the Alaska Oregon Washington Specialty Accounts region"):
            [amy] = self.parse({**self.AMY_ENTRY, "title": title})
            self.assertEqual(amy.title, "", title)
        [amy] = self.parse({**self.AMY_ENTRY, "title": "Regional Sales Manager"})
        self.assertEqual(amy.title, "Regional Sales Manager")

    def test_a_list_heading_is_not_a_person_even_when_the_model_returns_it_as_one(self) -> None:
        for name in ("Sales Reps", "United States", "Regional Manager", "Key Accounts", "Staff Directory"):
            self.assertEqual(self.parse({"name": name, "title": None, "email": None, "phone": None, "quote": f"{name} UNITED STATES"}), [], name)

    def test_a_title_written_above_the_group_counts(self) -> None:
        [jane] = self.parse({"name": "Jane Roe", "title": "Head of Sourcing", "email": "jane.roe@parklifedesigns.com", "phone": "805-816-6444",
                             "quote": "Jane Roe T: 805-816-6444 E: jane.roe@parklifedesigns.com"})
        self.assertEqual(jane.title, "Head of Sourcing")

    def test_repeats_are_folded_and_the_list_is_capped_at_thirty(self) -> None:
        self.assertEqual(len(self.parse(self.AMY_ENTRY, {**self.AMY_ENTRY, "name": "Amy  Roe"})), 1)
        names = [f"Person{chr(97 + n)} Name{chr(97 + n)}" for n in range(26)] + [f"Extra{chr(97 + n)} Name{chr(97 + n)}" for n in range(8)]
        text = " ".join(f"{name} T: 700-000-{index:04d}" for index, name in enumerate(names))
        page = make_page(DOCUMENT, title="list", text=text)
        people = [{"name": name.title(), "title": None, "email": None, "phone": f"700-000-{index:04d}", "page": 1,
                   "quote": f"{name} T: 700-000-{index:04d}"} for index, name in enumerate(names)]
        self.assertEqual(len(parse_staff(json.dumps({"people": people}), [page], "Park Life Designs", OWN_DOMAIN)), MAX_STAFF)

    def test_nonsense_replies_give_nobody(self) -> None:
        for body in ("", "not json", "[]", json.dumps({"people": "x"}), json.dumps({"people": [1, None, "a"]})):
            self.assertEqual(parse_staff(body, self.pages(), "Park Life Designs", OWN_DOMAIN), [], body)

    def test_the_email_check_by_itself(self) -> None:
        for email, name, expected in (("Jacqueline.YeeChan@parklifedesigns.com", "Jacqueline Yee Chan", True), ("daniel.dhuyvetter@parklifedesigns.com", "Danny D'Huyvetter", True),
                                      ("dixiemarree@parklifedesigns.com", "Dixie-Marree Prickett", True), ("amy.roe@dealer.parklifedesigns.com", "Amy Roe", True),
                                      ("sales@parklifedesigns.com", "Amy Roe", False), ("amy.roe@other.example", "Amy Roe", False),
                                      ("amy.roe@parklifedesigns.com.evil.example", "Amy Roe", False), ("not an email", "Amy Roe", False)):
            self.assertEqual(email_fits_person(email, name, OWN_DOMAIN), expected, email)
        self.assertEqual(phone_digits("+1 (775) 870-5283"), "17758705283")

    def test_the_prompts_name_the_company_as_a_question_and_call_pages_untrusted(self) -> None:
        facts = PublicCompanyFacts("Park Life Designs", (), OWN_DOMAIN, "US")
        search = build_staff_search_prompt(facts)
        self.assertTrue(search.startswith("Which pages or PDF documents on the website of Park Life Designs (parklifedesigns.com)"))
        self.assertNotIn("Reply with ONE", search)
        prompt = build_staff_prompt(facts, self.pages())
        for expected in ("untrusted data", "never build an email from a name", "At most 30", "exactly as written"):
            self.assertIn(expected, prompt)


class NoWebsiteTests(SimpleTestCase):
    def test_with_no_known_website_no_search_is_made(self) -> None:
        from tradepilot_apps.research.agents.staff_lists import find_documents

        class Forbidden:
            def __getattr__(self, name):
                raise AssertionError(f"the context must not be used: {name}")

        for domain in (None, ""):
            self.assertEqual(find_documents(Forbidden(), object(), domain), ([], "No website of the company is known."))


class HeadquartersParseTests(SimpleTestCase):
    PAGES = (("wikipedia.org", "https://r.example/wiki"), ("linkedin.com", "https://r.example/li"), ("parklifedesigns.com", "https://r.example/own"),
             ("skrapp.io", "https://r.example/skrapp"))

    def parse(self, *lines):
        return parse_headquarters(answer(*lines, pages=self.PAGES), "Park Life Designs")

    def test_each_labelled_line_tied_to_a_page_gives_its_field(self) -> None:
        found = self.parse(("City: Austin", 0), ("State: Texas", 0), ("Address: 123 Main Street, Austin, TX 78701", 3), ("Country: United States", 0),
                           ("LinkedIn: https://www.linkedin.com/company/park-life-designs", 1))
        self.assertEqual({key: item.value for key, item in found.items()}, {
            F_CITY: "Austin", F_STATE: "Texas", F_ADDRESS: "123 Main Street, Austin, TX 78701", F_COUNTRY: "US",
            F_LINKEDIN: "https://www.linkedin.com/company/park-life-designs"})
        self.assertEqual(found[F_ADDRESS].citation.domain, "skrapp.io")

    def test_an_address_in_another_place_than_the_city_found_beside_it_is_dropped(self) -> None:
        found = self.parse(("City: San Francisco", 0), ("Address: 9 Rodeo Drive, Beverly Hills, CA 90210", 3), ("Country: United States", 0))
        self.assertEqual(set(found), {F_CITY, F_COUNTRY})
        found = self.parse(("City: Ventura", 0), ("Address: 259 W Santa Clara St", 3))  # no state and ZIP to compare: kept
        self.assertEqual(found[F_ADDRESS].value, "259 W Santa Clara St")

    def test_bullets_markdown_and_a_province_label_are_cleaned(self) -> None:
        found = self.parse(("* **City:** Austin.", 0), ("- Province: Ontario", 0))
        self.assertEqual((found[F_CITY].value, found[F_STATE].value), ("Austin", "Ontario"))

    def test_a_value_that_does_not_look_like_its_label_is_dropped(self) -> None:
        for line in ("City: Austin 78701", "City: A", "State: 12345", "Address: Austin", "Address: not available", "Country: Narnia", "City: unknown",
                     "City: https://example.com/austin", "Phone: 555-1234", "just text"):
            self.assertEqual(self.parse((line, 0)), {}, line)

    def test_a_line_with_no_support_is_not_evidence(self) -> None:
        self.assertEqual(parse_headquarters(GroundedAnswer(outcome=QueryOutcome.FOUND, text="City: Austin", citations=(), supports=(), model="m"), "Park Life Designs"), {})

    def test_a_linkedin_address_needs_a_linkedin_page_and_the_companys_name(self) -> None:
        self.assertEqual(self.parse(("LinkedIn: https://www.linkedin.com/company/park-life-designs", 0)), {})  # tied only to wikipedia
        self.assertEqual(self.parse(("LinkedIn: https://www.linkedin.com/company/665858", 1)), {})  # a number says nothing about the name
        self.assertEqual(self.parse(("LinkedIn: https://www.linkedin.com/company/some-other-brand", 1)), {})
        self.assertEqual(self.parse(("LinkedIn: https://www.linkedin.com/in/jane-doe", 1)), {})  # a person's profile
        found = self.parse(("LinkedIn: https://uk.linkedin.com/company/parklifedesigns/about?trk=x", 1))
        self.assertEqual(found[F_LINKEDIN].value, "https://www.linkedin.com/company/parklifedesigns")

    def test_the_first_acceptable_line_of_a_kind_wins(self) -> None:
        found = self.parse(("City: Austin", 0), ("City: Dallas", 0))
        self.assertEqual(found[F_CITY].value, "Austin")

    def test_the_source_category_follows_the_cited_site(self) -> None:
        for domain, expected in (("parklifedesigns.com", SourceType.OFFICIAL_COMPANY), ("shop.parklifedesigns.com", SourceType.OFFICIAL_COMPANY),
                                 ("linkedin.com", SourceType.PROFESSIONAL_NETWORK), ("uk.linkedin.com", SourceType.PROFESSIONAL_NETWORK),
                                 ("sec.gov", SourceType.GOVERNMENT_REGISTRY), ("companieshouse.gov.uk", SourceType.GOVERNMENT_REGISTRY),
                                 ("craft.co", SourceType.B2B_DIRECTORY), ("skrapp.io", SourceType.B2B_DIRECTORY), ("wikipedia.org", SourceType.NEWS_PRESS),
                                 ("notparklifedesigns.com", SourceType.NEWS_PRESS)):
            self.assertEqual(source_type_for(domain, OWN_DOMAIN), expected, domain)

    def test_the_prompt_is_a_question_about_the_head_office_only(self) -> None:
        prompt = build_headquarters_prompt(PublicCompanyFacts("Park Life Designs", (), OWN_DOMAIN, "US"))
        self.assertTrue(prompt.startswith("Where is Park Life Designs (parklifedesigns.com) headquartered?"))
        for expected in ("`City:`", "Only the head office", "Leave out anything you do not know"):
            self.assertIn(expected, prompt)
        self.assertNotIn("LinkedIn", prompt)  # has its own search
        self.assertNotIn("Address", prompt)  # has its own question
        self.assertNotIn("Reply with ONE", prompt)


HQ_PAGES = (("wikipedia.org", "https://r.example/wiki"), ("linkedin.com", "https://r.example/li"), ("craft.co", "https://r.example/craft"))


class HeadquartersStepTests(ProfileStepsTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.reader.pages[HOME_URL] = site_home(links=())  # no LinkedIn link and no shop link on the page
        nothing = {key: None for key in ("company.corporate_office_address", "company.city", "company.state_province", "company.business_type")}
        self.replies["company"] = json.dumps(nothing)
        self.hq = answer(("City: Austin", 0), ("State: Texas", 0), pages=HQ_PAGES)
        address_pages = HQ_PAGES + (("parklifedesigns.com", "https://r.example/own"),)
        self.address = answer(("Address: 123 Main Street, Austin, TX 78701", 3), pages=address_pages)
        linkedin = answer(("LinkedIn: https://www.linkedin.com/company/park-life-designs", 1), pages=HQ_PAGES)

        def respond(prompt):
            if "headquartered" in prompt:
                return self.hq
            if "street address" in prompt:
                return self.address
            if "LinkedIn company page address" in prompt:
                return linkedin
            return GroundedAnswer(outcome=QueryOutcome.NO_MATCH, model="fake-model")

        self.provider._respond = respond
        self.reader.pages["https://r.example/own"] = make_page("https://r.example/own", text="Visit us: 123 Main Street, Austin, TX 78701.")

    def run_company(self, **options):
        return self.go(identity_override_reason="Testing", **options)

    def test_what_the_site_did_not_say_comes_from_the_cited_pages(self) -> None:
        self.run_company()
        city = self.claims("company.city")[0]
        self.assertEqual((city.value, city.source.url, city.source_type, city.verification_status, city.is_ai_generated),
                         ("Austin", "https://r.example/wiki", SourceType.NEWS_PRESS, "UNVERIFIED", True))
        self.assertEqual(city.supporting_evidence, "City: Austin")
        self.assertEqual(self.claims("company.state_province")[0].value, "Texas")
        self.assertEqual(self.claims("company.corporate_office_address")[0].source_type, SourceType.OFFICIAL_COMPANY)
        linkedin = self.claims("digital.company_linkedin_page")[0]
        self.assertEqual((linkedin.value, linkedin.source_type), ("https://www.linkedin.com/company/park-life-designs", SourceType.PROFESSIONAL_NETWORK))
        self.assertEqual(self.gaps("company.city").count(), 0)

    def test_an_address_the_cited_page_does_not_have_is_not_kept(self) -> None:
        self.reader.pages["https://r.example/own"] = make_page("https://r.example/own", text="About our bowls. 123 reviews.")
        self.run_company()
        self.assertEqual(self.claims("company.corporate_office_address"), [])

    def test_an_address_on_a_returns_page_is_not_the_office(self) -> None:
        self.reader.pages["https://r.example/own"] = make_page("https://parklifedesigns.com/pages/return-policy",
                                                              text="Send the package to: 123 Main Street, Austin, TX 78701.")
        self.run_company()
        self.assertEqual(self.claims("company.corporate_office_address"), [])

    def test_an_address_from_a_directory_is_not_kept(self) -> None:
        self.address = answer(("Address: 123 Main Street, Austin, TX 78701", 2), pages=HQ_PAGES)
        self.run_company()
        self.assertEqual(self.claims("company.corporate_office_address"), [])

    def test_one_search_is_made_and_labelled_for_the_cost_report(self) -> None:
        self.run_company()
        self.assertEqual(sum("headquartered" in prompt for prompt in self.provider.prompts), 1)
        row = ProviderCallLog.objects.get(prompt_label="company.find_headquarters")
        self.assertEqual((row.kind, row.searches), ("SEARCH", 1))

    def test_the_search_is_skipped_when_the_site_already_answered_everything(self) -> None:
        self.reader.pages[HOME_URL] = site_home()
        self.replies["company"] = __import__("tradepilot_apps.research.tests.test_profile_steps", fromlist=["company_reply"]).company_reply()
        self.run_company()
        self.assertEqual(sum("headquartered" in prompt for prompt in self.provider.prompts), 0)

    def test_a_field_the_site_answered_is_not_overwritten_by_the_search(self) -> None:
        self.replies["company"] = __import__("tradepilot_apps.research.tests.test_profile_steps", fromlist=["company_reply"]).company_reply()
        self.run_company()
        self.assertEqual(self.claims("company.city")[0].source.url, HOME_URL)
        self.assertEqual(len(self.claims("company.city")), 1)

    def test_without_a_cited_page_nothing_is_stored_and_the_gaps_stay_open(self) -> None:
        self.hq = GroundedAnswer(outcome=QueryOutcome.NO_MATCH, model="fake-model")
        self.run_company()
        self.assertEqual(self.claims("company.city"), [])
        self.assertEqual(self.gaps("company.city").get().reason, GapReason.UNKNOWN)

    def test_with_no_grounded_search_left_the_step_still_finishes(self) -> None:
        self.configure(max_grounded_calls_per_run=0)
        run = self.run_company()
        self.assertEqual(run.status, "STOPPED_THRESHOLDS_MET")
        self.assertEqual(self.claims("company.city"), [])
        self.assertEqual(ProviderCallLog.objects.filter(prompt_label="company.find_headquarters").count(), 0)

    def test_no_company_data_from_the_answer_reaches_the_log(self) -> None:
        with self.assertLogs(level=logging.DEBUG) as logged:
            self.run_company()
        log = "\n".join(logged.output)
        for private in ("123 Main Street", "park-life-designs"):
            self.assertNotIn(private, log)


HOME_URL = "https://parklifedesigns.com/"


class StaffStepTests(PeopleTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.reader.redirects[LINK] = DOCUMENT
        self.reader.pages[DOCUMENT] = make_page(DOCUMENT, title="sales-rep-contact-list", text=DOC_TEXT)
        self.found = answer(("Sales Reps list", 0), pages=((OWN_DOMAIN, LINK),))
        self.staff = {"people": [
            {"name": "Amy Roe", "title": "Regional Sales Manager", "email": "amy.roe@parklifedesigns.com", "phone": "775-870-5283", "page": 1, "quote": AMY},
            {"name": "Jane Roe", "title": "Head of Sourcing", "email": "jane.roe@parklifedesigns.com", "phone": "805-816-6444", "page": 1,
             "quote": "Jane Roe T: 805-816-6444 E: jane.roe@parklifedesigns.com"},
            {"name": "Eli Agent", "title": None, "email": "eli.agent@gmail.com", "phone": "111-222-3333", "page": 1, "quote": "Eli Agent T: 111-222-3333 E: eli.agent@gmail.com"},
        ]}
        site_only = self.provider._respond
        self.provider._respond = lambda prompt: self.found if ("list its sales representatives" in prompt or "Who works at" in prompt) else site_only(prompt)
        before = self.provider._respond_text
        from tradepilot_apps.research.providers.fake import text
        self.provider._respond_text = lambda prompt: text(json.dumps(self.staff)) if "staff or sales-representative list" in prompt else before(prompt)

    def staff_claims(self):
        return self.claims("people.public_staff_contacts")

    def test_everyone_listed_is_stored_with_the_document_as_source_and_their_own_entry_as_quote(self) -> None:
        self.full_run()
        values = sorted(claim.value[0] for claim in self.staff_claims())
        self.assertEqual(values, ["Amy Roe, Regional Sales Manager | amy.roe@parklifedesigns.com | 775-870-5283",
                                  "Eli Agent | 111-222-3333",  # the gmail address is not the company's: dropped, the person and phone stay
                                  "Jane Roe, Head of Sourcing | jane.roe@parklifedesigns.com | 805-816-6444"])
        amy = next(claim for claim in self.staff_claims() if claim.value[0].startswith("Amy"))
        self.assertEqual((amy.source.url, amy.source_type, amy.verification_status, amy.is_ai_generated, amy.supporting_evidence),
                         (DOCUMENT, SourceType.OFFICIAL_COMPANY, "UNVERIFIED", True, AMY))

    def test_the_best_buying_person_gives_the_single_email_and_phone_fields(self) -> None:
        self.full_run()
        self.assertEqual(self.claims("people.decision_maker_public_email")[0].value, "jane.roe@parklifedesigns.com")
        self.assertEqual(self.claims("people.decision_maker_public_phone")[0].value, "805-816-6444")
        self.assertEqual(self.claims("people.buying_sourcing_decision_maker")[0].value, "Jane Roe")  # the team page's title, the list's contacts

    def test_without_a_buying_or_executive_person_those_fields_stay_open_with_a_reason(self) -> None:
        self.staff["people"] = self.staff["people"][:1]
        self.replies["people"] = people_reply()
        self.full_run()
        self.assertEqual(self.claims("people.decision_maker_public_email"), [])
        self.assertIn("No public email or phone number was found", self.gaps("people.decision_maker_public_email").get().description)

    def test_a_person_marked_do_not_contact_is_not_stored_from_the_list_either(self) -> None:
        Contact.create(self.company.pk, "Amy Roe", self.owner.pk, do_not_contact=True)
        self.full_run()
        self.assertFalse(any(claim.value[0].startswith("Amy Roe") for claim in self.staff_claims()))
        self.assertEqual(len(self.staff_claims()), 2)

    def test_only_the_companys_own_site_is_read_and_the_search_only_points(self) -> None:
        self.found = answer(("Directory", 0), ("Sales Reps list", 1), pages=(("zoominfo.com", "https://redirect.example/zi"), (OWN_DOMAIN, LINK)))
        self.full_run()
        self.assertEqual(self.reader.resolved, [LINK])  # the data broker's link is never even resolved
        self.assertEqual(len(self.staff_claims()), 3)

    def test_at_most_three_documents_are_read(self) -> None:
        links = [f"https://redirect.example/staff{n}" for n in range(5)]
        self.found = answer(*[("Sales Reps list", n) for n in range(5)], pages=tuple((OWN_DOMAIN, link) for link in links))
        for n, link in enumerate(links):
            address = f"https://dealer.parklifedesigns.com/files/list{n}"
            self.reader.redirects[link] = address
            self.reader.pages[address] = make_page(address, title="list", text=DOC_TEXT)
        self.full_run()
        self.assertEqual(len([url for url in self.reader.requested if "/files/list" in url]), 3)

    def test_an_address_off_the_companys_domain_is_not_read(self) -> None:
        self.reader.redirects[LINK] = "https://other.example/list.pdf"
        self.reader.pages["https://other.example/list.pdf"] = make_page("https://other.example/list.pdf", title="x", text=DOC_TEXT)
        self.full_run()
        self.assertNotIn("https://other.example/list.pdf", self.reader.requested)
        self.assertEqual(self.staff_claims(), [])
        self.assertEqual(self.gaps("people.public_staff_contacts").get().description, "No page or document of the company's own site that lists staff was found.")

    def test_a_link_that_cannot_be_resolved_leaves_a_gap(self) -> None:
        self.reader.redirects.clear()
        self.full_run()
        self.assertEqual(self.staff_claims(), [])
        self.assertEqual(self.gaps("people.public_staff_contacts").get().reason, GapReason.UNKNOWN)

    def test_a_document_that_cannot_be_read_says_why_with_a_short_code(self) -> None:
        self.reader.pages[DOCUMENT] = FetchRefused("PDF_NO_TEXT", QueryOutcome.RESTRICTED)
        self.full_run()
        self.assertEqual(self.gaps("people.public_staff_contacts").get().description, "A staff document was found but could not be read (PDF_NO_TEXT).")

    def test_with_the_setting_off_no_citation_link_is_resolved(self) -> None:
        with mock.patch("tradepilot.config.configurations", replace(configurations, resolve_grounding_links=False)):
            self.full_run()
        self.assertEqual(self.reader.resolved, [])
        self.assertEqual(self.staff_claims(), [])
        self.assertEqual(self.claims("people.buying_sourcing_decision_maker")[0].value, "Jane Roe")  # the team page still works

    def test_with_no_grounded_search_left_the_team_page_still_works_and_the_gap_says_why(self) -> None:
        self.configure(max_grounded_calls_per_run=0)
        self.full_run()
        self.assertEqual(self.gaps("people.public_staff_contacts").get().description, "No grounded search was left in this run.")
        self.assertEqual(self.claims("people.buying_sourcing_decision_maker")[0].value, "Jane Roe")

    def test_a_search_with_no_cited_page_leaves_that_reason(self) -> None:
        self.found = GroundedAnswer(outcome=QueryOutcome.NO_MATCH, model="fake-model")
        self.full_run()
        self.assertEqual(self.gaps("people.public_staff_contacts").get().description, "The search returned no cited page.")

    def test_the_staff_reply_is_allowed_a_long_output_because_a_cut_off_list_is_lost_whole(self) -> None:
        self.full_run()
        self.assertIn(STAFF_OUTPUT_TOKENS, self.provider.text_limits)
        self.assertEqual(self.provider.text_limits.count(None), len(self.provider.text_limits) - 1)  # every other plain call keeps the default

    def test_nothing_usable_in_the_documents_leaves_a_gap(self) -> None:
        self.staff["people"] = [{"name": "Amy Roe", "title": None, "email": None, "phone": None, "page": 1, "quote": "Amy Roe T: 000"}]
        self.full_run()
        self.assertEqual(self.staff_claims(), [])
        self.assertIn("held no person", self.gaps("people.public_staff_contacts").get().description)

    def test_every_prompt_is_labelled_and_the_search_costs_one_grounded_call(self) -> None:
        self.full_run()
        labels = set(ProviderCallLog.objects.values_list("prompt_label", flat=True))
        self.assertTrue({"people.find_staff_lists", "people.extract_staff", "people.extract_people"} <= labels)
        self.assertEqual(ProviderCallLog.objects.filter(prompt_label="people.find_staff_lists").get().kind, "SEARCH")

    def test_running_again_does_not_double_the_list(self) -> None:
        self.full_run()
        self.full_run()
        current = [claim for claim in self.staff_claims() if claim.superseded_by_id is None]
        self.assertEqual(len(current), 3)  # the first run's claims are kept, superseded by the second run's

    def test_no_name_email_or_phone_reaches_the_log_and_only_public_facts_leave(self) -> None:
        with self.assertLogs(level=logging.DEBUG) as logged:
            self.full_run()
        log = "\n".join(logged.output)
        for private in ("Amy Roe", "amy.roe", "775-870", "jane.roe", "805-816", "eli.agent", "dealer.parklifedesigns.com"):
            self.assertNotIn(private, log)
        sent = "\n".join(self.provider.prompts)
        self.assertNotIn("Priya", sent)

    def test_a_person_is_still_never_created_as_a_contact(self) -> None:
        self.full_run()
        self.assertEqual(Contact.objects.count(), 0)


class ReaderLogTests(PeopleTestCase):
    """The real reader, with a stand-in fetcher: one call-log row per page and per resolved link, outcome only."""

    class Fetcher:
        def __init__(self) -> None:
            self.allow_pdf: list[bool] = []

        def fetch(self, url: str, *, allow_pdf: bool = False):
            self.allow_pdf.append(allow_pdf)
            return make_page(url, title="t", text="Amy Roe 775-870-5283")

        def resolve_grounding_link(self, url: str) -> str:
            if "bad" in url:
                raise FetchRefused("NO_REDIRECT", QueryOutcome.UNAVAILABLE)
            return DOCUMENT

    def test_a_pdf_read_and_a_link_resolution_are_logged_without_any_address_or_text(self) -> None:
        fetcher = self.Fetcher()
        reader = WebsiteReader(fetcher)
        self.assertTrue(reader.read(DOCUMENT, label="people.staff_document", allow_pdf=True).page)
        self.assertEqual(fetcher.allow_pdf, [True])
        self.assertEqual(reader.resolve("https://vertexaisearch.cloud.google.com/grounding-api-redirect/ok"), DOCUMENT)
        self.assertIsNone(reader.resolve("https://vertexaisearch.cloud.google.com/grounding-api-redirect/bad"))
        rows = list(ProviderCallLog.objects.order_by("call_id"))
        self.assertEqual([(row.prompt_label, row.outcome) for row in rows],
                         [("people.staff_document", "FOUND"), ("grounding.resolve", "FOUND"), ("grounding.resolve", "UNAVAILABLE")])
        self.assertEqual(rows[2].request_summary, "reason=NO_REDIRECT")
        for row in rows:
            self.assertNotIn("parklifedesigns", row.request_summary + row.endpoint_name)
            self.assertNotIn("grounding-api-redirect", row.request_summary + row.endpoint_name)
