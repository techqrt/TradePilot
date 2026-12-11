from unittest import mock

from django.test import SimpleTestCase

from tradepilot_apps.evidence.models import EvidenceClaim
from tradepilot_apps.evidence.tests.factories import make_definition
from tradepilot_apps.research.agents import apollo as apollo_agent
from tradepilot_apps.research.agents.common import ClaimWriter
from tradepilot_apps.research.agents.company import FACTS_QUESTION
from tradepilot_apps.research.agents.search_profile import find_profile
from tradepilot_apps.research.agents.size_band import BANDS, F_EMPLOYEE_BAND, band_of, employee_band
from tradepilot_apps.research.models import ResearchRun
from tradepilot_apps.research.tests.helpers import ResearchTestCase
from tradepilot_apps.research.tests.test_apollo import ApolloTestCase, ORG
from tradepilot_apps.research.tests.test_quality import answer

BAND_VALUES = [name for _, _, name in BANDS]


class EmployeeBandTests(SimpleTestCase):
    def test_a_number_or_a_range_inside_one_band_gives_that_band(self) -> None:
        cases = {
            "~3,000 to 4,000 employees globally": "1001-5000", "~3,000 to 4,000": "1001-5000", "100–200": "51-200",
            "166000 employees (Apollo estimate)": "10001+", "250": "201-500", "about 250 people": "201-500", "2.5k": "1001-5000",
            "1.2 million": "10001+", "8": "1-10", "approximately 45 staff": "11-50", "3,000 employees in 2024": "1001-5000",
            "more than 50,000": "10001+", "50,000+": "10001+", "under 10": "1-10", "200-500": None,
        }
        for text, band in cases.items():
            with self.subTest(text=text):
                self.assertEqual(employee_band(text), band)

    def test_vague_or_crossing_answers_give_no_band(self) -> None:
        for text in ("40-80", "10,000+", "over 500", "more than 200", "up to 50", "a few hundred", "", None,
                     "0", "Employees: 10, 50 or 500", "1,000-20,000", "120 staff, 150 or 180"):  # three numbers: unclear which is the headcount
            with self.subTest(text=text):
                self.assertIsNone(employee_band(text))
        self.assertEqual(employee_band("over 10,000 employees"), "10001+")  # over 10,000 is at least 10,001
        self.assertEqual(employee_band("10,001+"), "10001+")

    def test_whole_numbers_and_the_band_edges(self) -> None:
        for count, band in ((1, "1-10"), (10, "1-10"), (11, "11-50"), (50, "11-50"), (51, "51-200"), (200, "51-200"), (201, "201-500"),
                            (500, "201-500"), (501, "501-1000"), (1000, "501-1000"), (1001, "1001-5000"), (5000, "1001-5000"),
                            (5001, "5001-10000"), (10000, "5001-10000"), (10001, "10001+"), (0, None), (-5, None)):
            with self.subTest(count=count):
                self.assertEqual(employee_band(count), band)
                self.assertEqual(band_of(count), band)
        self.assertIsNone(employee_band(True))

    def test_every_band_name_is_an_allowed_value_of_the_field(self) -> None:
        import csv
        from pathlib import Path

        path = Path(__file__).resolve().parents[2] / "dictionary" / "data" / "field_dictionary_draft.csv"
        [row] = [r for r in csv.DictReader(path.open()) if r["field_key"] == F_EMPLOYEE_BAND]
        self.assertEqual(row["enum_values"].split("|"), BAND_VALUES)
        self.assertEqual((row["data_type"], row["owner_type"], row["min_source_categories"]), ("ENUM", "RESEARCH", "2"))


class SearchStepTests(ResearchTestCase):
    def setUp(self) -> None:
        super().setUp()
        for slot in FACTS_QUESTION.slots:
            make_definition(slot.key, owner_type="RESEARCH")
        self.band = make_definition(F_EMPLOYEE_BAND, owner_type="RESEARCH", data_type="ENUM", enum_values=BAND_VALUES, min_source_categories=2)
        self.run_ = ResearchRun.objects.create(company=self.company, objective="o", max_source_queries=5, requested_by=self.user)

    def search(self, *lines, domain="news.example"):
        context = mock.Mock(run=self.run_, model="m")
        context.ask.return_value = answer(*((line, domain) for line in lines))
        return find_profile(context, self.company, ClaimWriter(self.company, self.run_, "x"), FACTS_QUESTION, "acme.example")

    def claim(self, key):
        return EvidenceClaim.objects.filter(company=self.company, field_definition__field_key=key).first()

    def test_the_employee_answer_also_gives_the_band_from_the_same_line_and_page(self) -> None:
        self.assertEqual(self.search("Employees: about 3,000 to 4,000", "Revenue: $1 billion (2024)"), 3)
        size, band = self.claim("company.estimated_company_size"), self.claim(F_EMPLOYEE_BAND)
        self.assertEqual((size.value, band.value), ("about 3,000 to 4,000", "1001-5000"))
        self.assertEqual((band.source_id, band.supporting_evidence, band.source_type, band.verification_status),
                         (size.source_id, size.supporting_evidence, size.source_type, "UNVERIFIED"))
        self.assertEqual(band.research_run_id, self.run_.pk)

    def test_an_answer_crossing_two_bands_keeps_only_the_words(self) -> None:
        self.assertEqual(self.search("Employees: 40-80"), 1)
        self.assertEqual(self.claim("company.estimated_company_size").value, "40-80")
        self.assertIsNone(self.claim(F_EMPLOYEE_BAND))

    def test_no_band_when_the_words_could_not_be_stored(self) -> None:
        from tradepilot_apps.dictionary.models import FieldDefinition

        FieldDefinition.objects.filter(field_key="company.estimated_company_size").delete()
        self.search("Employees: 250")
        self.assertIsNone(self.claim(F_EMPLOYEE_BAND))

    def test_no_band_when_the_words_were_not_stored(self) -> None:
        self.assertEqual(self.search("Employees: 250", domain="reddit.com"), 0)  # a user-generated page is never evidence
        self.assertFalse(EvidenceClaim.objects.exists())


class ApolloBandTests(ApolloTestCase):
    def test_apollos_employee_number_becomes_the_band(self) -> None:
        self.run_apollo()
        self.assertEqual(self.values(apollo_agent.F_BAND), ["201-500"])
        band = EvidenceClaim.objects.get(field_definition=self.fields[apollo_agent.F_BAND])
        self.assertEqual((band.source_type, band.is_ai_generated), ("ENRICHMENT_APOLLO", False))

    def test_no_employee_number_no_band(self) -> None:
        self.org = {"organization": {**ORG["organization"], "estimated_num_employees": None}}
        self.run_apollo()
        self.assertEqual(self.values(apollo_agent.F_BAND), [])
