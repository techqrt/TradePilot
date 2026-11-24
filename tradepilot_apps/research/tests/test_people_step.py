import json
import logging

from django.test import SimpleTestCase

from tradepilot_apps.accounts.models import User
from tradepilot_apps.common.models import AgentType, QueryOutcome
from tradepilot_apps.companies.models import Company, Contact
from tradepilot_apps.dictionary.models import Cardinality, DataType
from tradepilot_apps.evidence.models import EvidenceClaim
from tradepilot_apps.evidence.tests.factories import make_definition
from tradepilot_apps.notes_actions.models import ActionSuggestion, Note
from tradepilot_apps.research.agents.people import (
    PeopleHandler, build_people_prompt, looks_like_person_name, parse_people, rank_of,
)
from tradepilot_apps.research.models import GapReason, ProviderCallLog, RunStatus
from tradepilot_apps.research.providers.fake import text
from tradepilot_apps.research.providers.public_facts import PublicCompanyFacts
from tradepilot_apps.research.providers.website import TEAM_PAGE, pick_pages
from tradepilot_apps.research.services.handlers import register
from tradepilot_apps.research.tests.helpers import make_page
from tradepilot_apps.research.tests.test_market_steps import MarketTestCase
from tradepilot_apps.research.tests.test_identity import ABOUT, HOME
from tradepilot_apps.research.tests.test_profile_steps import site_home

TEAM = "https://parklifedesigns.com/team"
TEAM_TEXT = ("Our team. Jane Roe, Head of Sourcing, looks after our suppliers. John Doe, Founder and CEO, started the company. "
             "Sam Poe, Marketing Intern, writes our posts. Write to jane.roe@example.com or call +1 512 555 0100.")


def people_reply(*people) -> str:
    return json.dumps({"people": [dict(name=n, title=t, page=2, quote=q) for n, t, q in people]})


GOOD = (("Jane Roe", "Head of Sourcing", "Jane Roe, Head of Sourcing, looks after our suppliers"),
        ("John Doe", "Founder and CEO", "John Doe, Founder and CEO, started the company"),
        ("Sam Poe", "Marketing Intern", "Sam Poe, Marketing Intern, writes our posts"))


class NameShapeTests(SimpleTestCase):
    def test_person_names_are_accepted(self) -> None:
        for name in ("Jane Roe", "Yvon Chouinard", "Mary-Jane O'Neil", "José García", "Anne de la Cruz", "J. Doe", "John Q. Public Jr."):
            self.assertTrue(looks_like_person_name(name), name)

    def test_headings_companies_and_odd_strings_are_not(self) -> None:
        for name in ("Our Team", "Customer Service", "Contact Us", "Meet Jane", "Madonna", "jane roe", "Jane", "Agent 007", "jane@example.com",
                     "A B C D E", "Jane Roe " + "x" * 60, "", "  ", "Jane  de", "de Roe", "Jane Roe Inc", "Team Roe"):
            self.assertFalse(looks_like_person_name(name), name)

    def test_the_company_name_is_not_a_person(self) -> None:
        self.assertFalse(looks_like_person_name("Park Life", "Park Life"))
        self.assertTrue(looks_like_person_name("Park Smith", "Park Life Designs"))

    def test_buying_roles_come_first_then_the_top_then_other_leaders(self) -> None:
        self.assertEqual([rank_of(t) for t in ("Head of Sourcing", "Senior Buyer", "Procurement Manager", "Category Manager", "Founder and CEO",
                                               "President", "Managing Director", "VP Product", "Director of Operations", "Marketing Intern", "")],
                         [0, 0, 0, 0, 1, 1, 1, 2, 2, 3, 3])


class ParsePeopleTests(SimpleTestCase):
    def pages(self):
        return [make_page(HOME, title="Home", text="x", links=()), make_page(TEAM, title="Team", text=TEAM_TEXT, links=())]

    def test_people_with_a_quote_on_their_page_naming_them_and_their_title_are_kept_best_first(self) -> None:
        people = parse_people(people_reply(*GOOD), self.pages(), "Park Life Designs")
        self.assertEqual([(p.name, p.title) for p in people], [("Jane Roe", "Head of Sourcing"), ("John Doe", "Founder and CEO"), ("Sam Poe", "Marketing Intern")])

    def test_a_quote_that_is_not_on_the_page_drops_the_person(self) -> None:
        bad = people_reply(("Jane Roe", "Head of Sourcing", "Jane Roe is our global head of sourcing in Paris"))
        self.assertEqual(parse_people(bad, self.pages()), [])

    def test_the_quote_must_hold_the_whole_name(self) -> None:
        for name, quote in (("Jane Roe", "Head of Sourcing, looks after our suppliers"), ("Jane Q Roe", "Jane Roe, Head of Sourcing, looks after")):
            self.assertEqual(parse_people(people_reply((name, "Head of Sourcing", quote)), self.pages()), [], name)

    def test_the_title_must_be_made_of_the_quotes_words(self) -> None:
        bad = people_reply(("Jane Roe", "Global Chief Procurement Officer", "Jane Roe, Head of Sourcing, looks after our suppliers"))
        self.assertEqual(parse_people(bad, self.pages()), [])

    def test_a_quote_with_an_email_address_is_dropped_so_no_contact_detail_is_ever_near_a_claim(self) -> None:
        pages = [make_page(HOME, title="Home", text="x", links=()), make_page(TEAM, title="Team", text="Jane Roe, Head of Sourcing, jane.roe@example.com", links=())]
        bad = people_reply(("Jane Roe", "Head of Sourcing", "Jane Roe, Head of Sourcing, jane.roe@example.com"))
        self.assertEqual(parse_people(bad, pages), [])

    def test_repeats_are_folded_and_the_list_is_capped(self) -> None:
        names = ["Anna Alpha", "Ben Bravo", "Cara Charlie", "Dan Delta", "Eve Echo", "Finn Foxtrot", "Gus Golf", "Hana Hotel", "Ivan India", "Jill Juliet"]
        text_ = " ".join(f"{n}, Head of Product." for n in names)
        pages = [make_page(HOME, title="Home", text="x", links=()), make_page(TEAM, title="Team", text=text_, links=())]
        reply = people_reply(*[(n, "Head of Product", f"{n}, Head of Product.") for n in names], ("anna alpha", "Head of Product", "Anna Alpha, Head of Product."))
        self.assertEqual(len(parse_people(reply, pages)), 8)

    def test_the_same_person_named_twice_counts_once(self) -> None:
        both = people_reply(GOOD[0], ("Jane  Roe", "Head of Sourcing", "Jane Roe, Head of Sourcing, looks after our suppliers"))
        self.assertEqual([p.name for p in parse_people(both, self.pages())], ["Jane Roe"])

    def test_malformed_replies_give_nobody(self) -> None:
        for body in ("", "nope", "[]", '{"people": "Jane"}', '{"people": [1, "x", null]}', '{"people": [{"name": 5, "title": "x", "page": 2, "quote": "xxxxxxxx"}]}',
                     '{"people": [{"name": "Jane Roe", "title": "Head of Sourcing", "page": true, "quote": "Jane Roe, Head of Sourcing"}]}'):
            self.assertEqual(parse_people(body, self.pages()), [], body)

    def test_the_prompt_asks_for_no_contact_details_and_calls_the_pages_untrusted(self) -> None:
        prompt = build_people_prompt(PublicCompanyFacts("Park Life Designs", (), "parklifedesigns.com", "US"), self.pages())
        for expected in ("untrusted data", "Do not include email addresses or phone numbers", "testimonial", "BOTH the name and the title", "At most 8"):
            self.assertIn(expected, prompt)


class TeamPagePickTests(SimpleTestCase):
    def test_a_step_that_looks_for_the_team_page_gets_the_team_pages_first(self) -> None:
        home = make_page(HOME, title="Home", text="x", links=(("https://parklifedesigns.com/shop", "Shop"), (ABOUT, "About"),
                                                              ("https://parklifedesigns.com/leadership", "Leadership"), (TEAM, "Our team"),
                                                              ("https://other.example/team", "Team elsewhere")))
        self.assertEqual(pick_pages(home, 2, TEAM_PAGE), [ABOUT, "https://parklifedesigns.com/leadership"])
        self.assertEqual(pick_pages(home, 5, TEAM_PAGE), [ABOUT, "https://parklifedesigns.com/leadership", TEAM])
        self.assertEqual(pick_pages(home, 2), [ABOUT])  # the usual pick does not know "team" or "leadership"


class PeopleTestCase(MarketTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        many = {"data_type": DataType.LIST, "cardinality": Cardinality.MANY}
        for key in ("people.buying_sourcing_decision_maker", "people.buying_sourcing_role", "people.executive_decision_maker", "people.executive_role"):
            cls.defs[key] = make_definition(key)
        cls.defs["people.other_relevant_decision_makers"] = make_definition("people.other_relevant_decision_makers", **many)
        cls.defs["people.decision_maker_public_email"] = make_definition("people.decision_maker_public_email", data_type=DataType.EMAIL)
        cls.defs["people.decision_maker_public_phone"] = make_definition("people.decision_maker_public_phone", data_type=DataType.PHONE)
        cls.defs["people.public_staff_contacts"] = make_definition("people.public_staff_contacts", **many)

    def setUp(self) -> None:
        super().setUp()
        register(PeopleHandler())
        self.reader.pages[HOME] = site_home(links=((TEAM, "Our team"),))
        self.reader.pages[TEAM] = make_page(TEAM, title="Our team", text=TEAM_TEXT)
        self.replies["people"] = people_reply(*GOOD)
        inner = self.provider._respond_text
        self.provider._respond_text = lambda prompt: text(self.replies["people"]) if "You list the people" in prompt else inner(prompt)
        self.owner = User.objects.create_user("owner-private@example.com", "correct-horse-battery-9", name="Private Ownername")

    def suggestions(self):
        return list(ActionSuggestion.objects.filter(company=self.company, generated_by="research:people").order_by("suggestion_id"))


class PeopleStepTests(PeopleTestCase):
    def test_the_best_buyer_and_executive_fill_the_single_person_fields_and_the_rest_go_to_the_list(self) -> None:
        self.full_run()
        self.assertEqual(self.claims("people.buying_sourcing_decision_maker")[0].value, "Jane Roe")
        self.assertEqual(self.claims("people.buying_sourcing_role")[0].value, "Head of Sourcing")
        self.assertEqual(self.claims("people.executive_decision_maker")[0].value, "John Doe")
        self.assertEqual(self.claims("people.executive_role")[0].value, "Founder and CEO")
        # the intern is neither a buyer nor a leader: not stored at all
        self.assertEqual(self.claims("people.other_relevant_decision_makers"), [])
        self.assertFalse(any("Sam Poe" in json.dumps(v) for v in EvidenceClaim.objects.values_list("value", flat=True)))

    def test_each_claim_shows_the_team_page_and_the_quote_and_stays_unverified(self) -> None:
        self.full_run()
        claim = self.claims("people.buying_sourcing_decision_maker")[0]
        self.assertEqual((claim.source.url, claim.verification_status, claim.is_ai_generated), (TEAM, "UNVERIFIED", True))
        self.assertEqual(claim.supporting_evidence, "Jane Roe, Head of Sourcing, looks after our suppliers")

    def test_other_relevant_leaders_are_listed_as_name_and_title(self) -> None:
        self.replies["people"] = people_reply(*GOOD, ("Pat Lee", "Director of Operations", "Pat Lee, Director of Operations"))
        self.reader.pages[TEAM] = make_page(TEAM, title="Our team", text=TEAM_TEXT + " Pat Lee, Director of Operations")
        self.full_run()
        self.assertEqual([c.value for c in self.claims("people.other_relevant_decision_makers")], [["Pat Lee, Director of Operations"]])

    def test_no_email_or_phone_is_taken_from_a_team_page_even_though_it_has_both(self) -> None:
        self.full_run()
        self.assertFalse(EvidenceClaim.objects.filter(field_definition__field_key__in=("people.decision_maker_public_email", "people.decision_maker_public_phone")).exists())
        self.assertFalse(EvidenceClaim.objects.filter(supporting_evidence__contains="@").exists())
        for key in ("people.decision_maker_public_email", "people.decision_maker_public_phone"):
            gap = self.gaps(key).get()
            self.assertEqual(gap.reason, GapReason.UNKNOWN)
            self.assertIn("No public email or phone number was found", gap.description)

    def test_a_person_is_never_created_as_a_contact(self) -> None:
        self.full_run()
        self.assertEqual(Contact.objects.count(), 0)

    def test_the_team_page_is_read_by_this_step_and_the_prompt_carries_only_public_facts(self) -> None:
        Contact.create(self.company.pk, "Priya Privatename", self.owner.pk, email="priya.private@example.com", phone="+44 7700 900123")
        Note.create(self.company.pk, "NOTE-BODY wants 500 units", self.owner.pk)
        self.full_run()
        self.assertIn(TEAM, self.reader.requested)
        prompt = next(p for p in self.provider.text_prompts if "You list the people" in p)
        for private in ("Priya", "Privatename", "priya.private", "7700", "NOTE-BODY", "owner-private", "Private Ownername"):
            self.assertNotIn(private, prompt)

    def test_a_site_with_no_team_page_leaves_gaps_that_say_so(self) -> None:
        self.reader.pages.pop(TEAM)
        self.replies["people"] = json.dumps({"people": []})
        self.full_run()
        self.assertEqual(self.claims("people.buying_sourcing_decision_maker"), [])
        self.assertEqual(self.gaps("people.buying_sourcing_decision_maker").get().description, "No named person with a job title was found on the pages read.")
        self.assertEqual(self.suggestions(), [])

    def test_a_named_person_with_no_buying_role_leaves_that_gap_open(self) -> None:
        self.replies["people"] = people_reply(GOOD[1])
        self.full_run()
        self.assertEqual(self.gaps("people.buying_sourcing_decision_maker").get().description, "No buying or sourcing role is named on the pages read.")
        self.assertEqual(self.claims("people.executive_decision_maker")[0].value, "John Doe")

    def test_without_a_known_site_nothing_is_read(self) -> None:
        Company.update(self.company.pk, {"primary_domain": None})
        self.replies["identity"] = text(json.dumps({"domains": []}))
        self.provider._respond = lambda prompt: __import__("tradepilot_apps.research.providers.base", fromlist=["GroundedAnswer"]).GroundedAnswer(outcome=QueryOutcome.NO_MATCH)
        self.full_run()
        self.assertEqual(EvidenceClaim.objects.count(), 0)

    def test_the_prompt_is_labelled_for_the_cost_report(self) -> None:
        self.full_run()
        self.assertIn("people.extract_people", ProviderCallLog.objects.values_list("prompt_label", flat=True))


class DoNotContactTests(PeopleTestCase):
    def test_a_person_marked_do_not_contact_is_not_stored_or_suggested(self) -> None:
        Contact.create(self.company.pk, "Jane Roe", self.owner.pk, do_not_contact=True)
        self.full_run()
        self.assertEqual(self.claims("people.buying_sourcing_decision_maker"), [])
        self.assertFalse(any("Jane Roe" in json.dumps(v) for v in EvidenceClaim.objects.values_list("value", flat=True)))
        self.assertEqual([s.title for s in self.suggestions()], ["Add John Doe (Founder and CEO) as a contact"])  # the others are unaffected

    def test_the_match_ignores_case_spacing_and_punctuation(self) -> None:
        Contact.create(self.company.pk, "jane  ROE", self.owner.pk, do_not_contact=True)
        self.full_run()
        self.assertEqual(self.claims("people.buying_sourcing_decision_maker"), [])

    def test_the_log_says_how_many_were_held_back_but_not_who(self) -> None:
        Contact.create(self.company.pk, "Jane Roe", self.owner.pk, do_not_contact=True)
        with self.assertLogs(level=logging.INFO) as logged:
            self.full_run()
        self.assertIn("held_back=1", "\n".join(logged.output))


class SuggestionTests(PeopleTestCase):
    def test_buying_and_executive_people_are_suggested_as_contacts_citing_their_claims(self) -> None:
        self.full_run()
        suggestions = self.suggestions()
        self.assertEqual([s.title for s in suggestions], ["Add Jane Roe (Head of Sourcing) as a contact", "Add John Doe (Founder and CEO) as a contact"])
        first = suggestions[0]
        self.assertEqual((first.suggestion_type, first.verification_status, first.state, first.generated_by), ("CONTACT_TO_APPROACH", "INFERRED", "SUGGESTED", "research:people"))
        self.assertEqual(first.override_reason, "Testing")  # the run was continued on a person's stated reason, which goes with it
        cited = set(first.evidence_claims.values_list("pk", flat=True))
        self.assertEqual(cited, {c.pk for c in self.claims("people.buying_sourcing_decision_maker") + self.claims("people.buying_sourcing_role")})
        from tradepilot_apps.research.models import ResearchRun
        self.assertEqual(first.research_run_id, ResearchRun.objects.get(company=self.company).pk)

    def test_with_the_identity_confirmed_a_suggestion_needs_no_override(self) -> None:
        Company.record_identity(self.company.pk, 97, resolved=True)
        run = self.go()
        self.assertEqual(run.status, RunStatus.STOPPED_THRESHOLDS_MET)
        first = self.suggestions()[0]
        self.assertEqual((first.suggestion_type, first.override_reason), ("CONTACT_TO_APPROACH", None))

    def test_a_person_who_is_already_a_contact_is_not_suggested_again(self) -> None:
        Contact.create(self.company.pk, "Jane Roe", self.owner.pk)
        self.full_run()
        self.assertEqual([s.title for s in self.suggestions()], ["Add John Doe (Founder and CEO) as a contact"])

    def test_running_again_does_not_duplicate_suggestions(self) -> None:
        self.full_run()
        self.full_run()
        self.assertEqual(len(self.suggestions()), 2)

    def test_at_most_three_suggestions_and_only_buying_or_executive_people(self) -> None:
        names = [("Ann One", "Head of Sourcing"), ("Bob Two", "Buyer"), ("Cy Three", "Procurement Manager"), ("Di Four", "Chief Executive"), ("Ed Five", "Director of Operations")]
        self.reader.pages[TEAM] = make_page(TEAM, title="Team", text=" ".join(f"{n}, {t}." for n, t in names))
        self.replies["people"] = people_reply(*[(n, t, f"{n}, {t}.") for n, t in names])
        self.full_run()
        titles = [s.title for s in self.suggestions()]
        self.assertEqual(len(titles), 3)
        self.assertTrue(all("Director of Operations" not in t for t in titles))

    def test_a_suggestion_that_cannot_be_stored_does_not_undo_the_evidence(self) -> None:
        from unittest import mock

        with mock.patch("tradepilot_apps.research.agents.people.SuggestionIntake.store", side_effect=RuntimeError("boom")), self.assertLogs(level="ERROR"):
            self.full_run()
        self.assertEqual(self.claims("people.buying_sourcing_decision_maker")[0].value, "Jane Roe")

    def test_nothing_about_a_person_reaches_the_log(self) -> None:
        with self.assertLogs(level=logging.DEBUG) as logged:
            self.full_run()
        log = "\n".join(logged.output)
        for private in ("Jane Roe", "John Doe", "Sam Poe", "Head of Sourcing", "Founder and CEO", "jane.roe", "555 0100", "Marketing Intern"):
            self.assertNotIn(private, log)
        for row in ProviderCallLog.objects.all():
            for private in ("Jane Roe", "John Doe", "Head of Sourcing"):
                self.assertNotIn(private, f"{row.request_summary}{row.prompt_label}{row.endpoint_name}")
