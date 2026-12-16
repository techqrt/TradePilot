import json
from unittest import mock

from tradepilot_apps.companies.models import Company, CompanyAlias, Contact
from tradepilot_apps.companies.tests.api_base import CompaniesApiTestCase
from tradepilot_apps.intake.models import InputType, IntakeRecord
from tradepilot_apps.notes_actions.models import Note
from tradepilot_apps.research.models import ResearchCriteria, ResearchRun
from tradepilot_apps.research.providers.public_facts import public_facts
from tradepilot_apps.research.tests.helpers import ResearchSwitchedOn

CREATE = "companies-company-create"


class CreateInputsTests(ResearchSwitchedOn, CompaniesApiTestCase):
    def create(self, **payload):
        return self.post(CREATE, {"display_name": "Park Life Designs", **payload})

    def company(self, response) -> Company:
        self.assertEqual(response.status_code, 201, response.content)
        return Company.objects.get(pk=response.json()["data"]["companyId"])

    def test_without_the_new_fields_nothing_extra_is_saved(self):
        company = self.company(self.create())
        self.assertIsNone(company.primary_domain)
        self.assertEqual((CompanyAlias.objects.count(), Contact.objects.count(), Note.objects.count(), IntakeRecord.objects.count()), (0, 0, 0, 0))

    def test_all_the_details_are_stored_as_the_person_gave_them(self):
        company = self.company(self.create(brand_name="Pet Park", contact_name="Jo Sample", contact_email="jo@parklifedesigns.com",
                                           contact_phone="+1 512 555 0100", notes_type="MEETING_NOTES", notes_text="Sells through Home Depot.",
                                           research_objective="Find the buyer"))
        alias = CompanyAlias.objects.get()
        self.assertEqual((alias.alias_type, alias.value, alias.verification_status), ("BRAND", "Pet Park", "USER_PROVIDED"))
        contact = Contact.objects.get()
        self.assertEqual((contact.full_name, contact.email, contact.phone, contact.company_id),
                         ("Jo Sample", "jo@parklifedesigns.com", "+1 512 555 0100", company.pk))
        note = Note.objects.get()
        self.assertEqual((note.note_type, note.content, note.verification_status), ("MEETING", "Sells through Home Depot.", "USER_PROVIDED"))
        intake = IntakeRecord.objects.get()
        self.assertEqual((intake.input_type, intake.research_objective, intake.submitted_by_id),
                         (InputType.MEETING_NOTES, "Find the buyer", self.user.pk))
        self.assertEqual(json.loads(intake.raw_text)["contact_name"], "Jo Sample")
        self.assertEqual(company.primary_domain, "parklifedesigns.com")

    def test_research_is_told_the_brand_and_domain_but_not_the_private_details(self):
        company = self.company(self.create(brand_name="Pet Park", contact_name="Jo Sample", contact_email="jo@parklifedesigns.com",
                                           notes_text="Secret margin note"))
        facts = public_facts(company)
        self.assertEqual(facts.as_subject(), "Park Life Designs (parklifedesigns.com, also known as Pet Park)")
        for private in ("Jo Sample", "jo@", "Secret"):
            self.assertNotIn(private, facts.as_prompt_block())

    def test_a_free_mail_or_unrelated_address_is_not_taken_as_the_website(self):
        company = self.company(self.create(contact_email="someone@gmail.com", notes_text="Saw them at https://www.homedepot.com/pets"))
        self.assertIsNone(company.primary_domain)

    def test_a_link_in_the_notes_that_matches_the_brand_is_used(self):
        company = self.company(self.create(brand_name="Acme Pet Bowls", notes_text="Catalogue on www.acmepetbowls.com, ask for samples."))
        self.assertEqual(company.primary_domain, "acmepetbowls.com")

    def test_a_given_website_is_never_replaced(self):
        company = self.company(self.create(primary_domain="other.com", contact_email="jo@parklifedesigns.com"))
        self.assertEqual(company.primary_domain, "other.com")

    def test_a_brand_equal_to_the_company_name_is_not_repeated(self):
        self.company(self.create(brand_name="park life designs"))
        self.assertEqual(CompanyAlias.objects.count(), 0)

    def test_bad_input_creates_nothing(self):
        for payload in ({"contact_email": "not-an-email"}, {"notes_type": "BUSINESS_CARD_IMAGE"}, {"notes_text": "x" * 5001}):
            self.assertEqual(self.create(**payload).status_code, 400, payload)
        self.assertEqual(self.create(criteria_id=999).status_code, 404)
        self.assertEqual((Company.objects.count(), Note.objects.count(), IntakeRecord.objects.count()), (0, 0, 0))

    def test_a_failure_while_saving_a_detail_leaves_no_company(self):
        with mock.patch("tradepilot_apps.companies.services.create_inputs.Note.create", side_effect=RuntimeError("boom")):
            self.assertEqual(self.create(brand_name="Pet Park", notes_text="hello").status_code, 500)
        self.assertEqual((Company.objects.count(), CompanyAlias.objects.count()), (0, 0))

    def test_details_are_saved_before_research_starts_and_criteria_are_used(self):
        self.switch_research_on()
        criteria = ResearchCriteria.objects.create(name="Basics", questions=["WHAT_IT_SELLS"], sources=["LLM_WEB_SEARCH"], created_by=self.user)
        with mock.patch("tradepilot_apps.research.services.trigger.ResearchRuns.start") as start:
            with self.captureOnCommitCallbacks(execute=True):
                self.create(criteria_id=criteria.pk, brand_name="Pet Park")
        self.assertEqual(start.call_args.kwargs["criteria"], criteria)
        self.assertTrue(CompanyAlias.objects.filter(company_id=start.call_args.args[0]).exists())

    def test_no_typed_detail_reaches_the_logs(self):
        with self.assertLogs(level="DEBUG") as captured:
            self.company(self.create(brand_name="MARKBRAND", contact_name="MARKNAME", contact_email="mark@markmail.com", notes_text="MARKNOTE"))
        self.assertNotRegex("\n".join(captured.output).lower(), "mark(brand|name|mail|note|@)")
