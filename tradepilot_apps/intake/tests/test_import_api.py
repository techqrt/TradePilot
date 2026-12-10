import io
import json
import logging
from dataclasses import replace
from datetime import date
from pathlib import Path
from unittest import mock

import openpyxl.xml
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.urls import reverse
from openpyxl import Workbook

from tradepilot.config import configurations
from tradepilot_apps.accounts.models import User
from tradepilot_apps.common.models import VerificationStatus
from tradepilot_apps.companies.models import Company, Contact
from tradepilot_apps.companies.tests.api_base import CompaniesApiTestCase
from tradepilot_apps.dictionary.models import DictionaryStatus, FieldDefinition
from tradepilot_apps.evidence.models import EvidenceClaim, ProfileField
from tradepilot_apps.evidence.services import erasure
from tradepilot_apps.intake import validators
from tradepilot_apps.intake.models import BatchStatus, ExtractionStatus, ImportBatch, IntakeRecord
from tradepilot_apps.intake.services import file_reader
from tradepilot_apps.intake.services.importer import Importer
from tradepilot_apps.notes_actions.models import Note
from tradepilot_apps.research.models import ResearchRun

DICTIONARY = Path(__file__).resolve().parents[2] / "dictionary" / "data" / "field_dictionary_draft.csv"
CREATE, MAPPING, RUN = "intake-import-create", "intake-import-update-mapping", "intake-import-run"
DELETE, GET, LIST, ROWS = "intake-import-delete", "intake-import-get", "intake-import-get-all", "intake-import-row-get-all"

HEADER = ["Company", "Website", "Country", "Category", "Buyer type", "Contact name", "Title", "Email", "Phone",
          "Stage", "Value", "Probability", "Order date", "Notes", "HS code"]
MAPPED = {
    "company_name": "Company", "website": "Website", "country": "Country", "product_category": "Category",
    "buyer_type": "Buyer type", "contact_name": "Contact name", "contact_job_title": "Title", "contact_email": "Email",
    "contact_phone": "Phone", "stage": "Stage", "opportunity_value": "Value", "probability": "Probability",
    "expected_order_date": "Order date", "note": "Notes",
}
FULL = ["Example Home AB", "https://www.example-home.example/shop", "Sweden", "Cushion covers", "Retailer", "Dana Importperson",
        "Buyer", "Dana@Example-Home.example", "+46 8 123 456", "quotation", "12000.50", "60%", "2027-03-01", "Met at a fair", "6304"]


def row(**values) -> list[str]:
    """A row of the standard file, by column name."""
    return [values.get(column, "") for column in HEADER]


def named(name: str, **values) -> list[str]:
    return row(Company=name, **values)


def csv_bytes(rows: list[list[str]]) -> bytes:
    import csv

    buffer = io.StringIO()
    csv.writer(buffer).writerows(rows)
    return buffer.getvalue().encode("utf-8")


def xlsx_bytes(rows: list[list], formats: dict | None = None) -> bytes:
    book = Workbook()
    for values in rows:
        book.active.append(values)
    for cell, number_format in (formats or {}).items():
        book.active[cell].number_format = number_format
    book.create_sheet("Other").append(["not read"])
    buffer = io.BytesIO()
    book.save(buffer)
    return buffer.getvalue()


class ImportTestCase(CompaniesApiTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        call_command("load_field_dictionary", str(DICTIONARY), stdout=io.StringIO())

    def send(self, content: bytes, name: str = "prospects.csv"):
        return self.client.post(reverse(CREATE), {"file": SimpleUploadedFile(name, content)}, format="multipart")

    def upload(self, *rows: list[str], header: list[str] = HEADER) -> int:
        response = self.send(csv_bytes([header, *rows]))
        self.assertEqual(response.status_code, 201, response.content)
        return response.json()["data"]["batchId"]

    def mapped(self, *rows: list[str], mapping: dict | None = None) -> int:
        batch_id = self.upload(*rows)
        response = self.put(MAPPING, {"batch_id": batch_id, "mapping": mapping or MAPPED})
        self.assertEqual(response.status_code, 200, response.content)
        return batch_id

    def review(self, batch_id: int, **query) -> list[dict]:
        response = self.get(ROWS, batch_id=batch_id, limit=100, **query)
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()["data"]["data"]

    def run_import(self, batch_id: int, **body) -> dict:
        response = self.put(RUN, {"batch_id": batch_id, **body})
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()["data"]

    def counts(self, data: dict) -> tuple:
        return data["status"], data["importedCount"], data["skippedCount"], data["failedCount"]

    def value(self, company: Company, key: str):
        return ProfileField.objects.get(company=company, field_definition__field_key=key)


class UploadTests(ImportTestCase):
    def test_a_csv_is_stored_as_given_and_nothing_else_is_created(self) -> None:
        content = "﻿".encode("utf-8") + csv_bytes([HEADER, FULL, row(), named("  Second  ")])
        response = self.send(content)
        self.assertEqual(response.status_code, 201, response.content)
        data = response.json()["data"]
        self.assertEqual((data["rowCount"], data["status"], data["columns"], data["mapping"]), (2, "PENDING", HEADER, {}))
        self.assertEqual(data["suggestedMapping"], MAPPED)
        self.assertEqual((data["fileName"], data["createdById"], data["createdByName"]), ("prospects.csv", self.user.pk, "Example Sales"))
        records = list(IntakeRecord.objects.order_by("intake_id"))
        self.assertEqual([json.loads(record.raw_text) for record in records], [FULL, named("  Second  ")])
        self.assertEqual([record.extracted["rowNumber"] for record in records], [2, 4])  # the empty row keeps its number
        self.assertEqual({(r.input_type, r.submitted_by_id, r.company_id) for r in records}, {("IMPORT_ROW", self.user.pk, None)})
        self.assertFalse(Company.objects.exists())

    def test_a_workbook_is_read_from_its_first_sheet_as_a_person_sees_it(self) -> None:
        content = xlsx_bytes([["Company", "Value", "Probability", "Order date", "Flag"], ["A", 12000, 0.6, date(2027, 3, 1), True],
                              [], ["B", 10.5, 55, None, False]], formats={"C2": "0%"})
        response = self.send(content, "Prospects.XLSX")
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(response.json()["data"]["columns"], ["Company", "Value", "Probability", "Order date", "Flag"])
        self.assertEqual([json.loads(r.raw_text) for r in IntakeRecord.objects.order_by("intake_id")],
                         [["A", "12000", "60%", "2027-03-01", "TRUE"], ["B", "10.5", "55", "", "FALSE"]])

    def test_xml_attacks_on_a_workbook_are_guarded(self) -> None:
        self.assertTrue(openpyxl.xml.DEFUSEDXML)

    def test_blank_and_repeated_column_names_are_made_distinct(self) -> None:
        response = self.send(csv_bytes([["Name", "", "Name", "", ""], ["a", "b", "c", "", ""]]))
        self.assertEqual(response.json()["data"]["columns"], ["Name", "Column 2", "Name (2)"])
        self.assertEqual(response.json()["data"]["suggestedMapping"], {"company_name": "Name"})

    def refused(self, content: bytes, name: str, message: str) -> None:
        response = self.send(content, name)
        self.assertEqual(response.status_code, 400, response.content)
        self.assertIn(message, self.errors(response))
        self.assertFalse(ImportBatch.objects.exists())

    def test_files_that_cannot_be_imported_are_refused_and_nothing_is_stored(self) -> None:
        self.refused(b"a,b\n1,2", "prospects.txt", "Upload a .csv or .xlsx file")
        self.refused(b"a,b\n1,2", "prospects.xls", "Upload a .csv or .xlsx file")
        self.refused("Company\nCaf\xe9".encode("latin-1"), "a.csv", "UTF-8")
        self.refused(b"Company\n\x00", "a.csv", "could not be read")
        self.refused(b'Company\n"never closed', "a.csv", "could not be read")
        self.refused(b"not a zip", "a.xlsx", "could not be read")
        self.refused(b"", "a.csv", "empty")
        self.refused(b"\n\n", "a.csv", "column names")
        self.refused(b"Company,Website\n,\n", "a.csv", "no rows")
        self.refused(xlsx_bytes([["Company"]]), "a.xlsx", "no rows")

    def test_the_limits_on_rows_columns_and_size(self) -> None:
        header = ["Company"]
        self.refused(csv_bytes([header, *[[f"c{n}"] for n in range(1001)]]), "a.csv", "at most 1,000")
        self.assertEqual(self.send(csv_bytes([header, *[[f"c{n}"] for n in range(1000)]])).status_code, 201)
        ImportBatch.objects.first().records.all().delete()
        ImportBatch.objects.all().delete()
        for name, content in (("a.csv", csv_bytes([[f"h{n}" for n in range(101)], ["x"] * 101])),
                              ("a.xlsx", xlsx_bytes([[f"h{n}" for n in range(101)], ["x"] * 101]))):
            self.refused(content, name, "at most 100")
        with mock.patch.object(validators, "configurations", replace(configurations, upload_max_mb=0)):
            self.refused(csv_bytes([header, ["x"]]), "a.csv", "larger than 0 MB")
        with mock.patch.object(file_reader, "MAX_UNPACKED_BYTES", 10):
            self.refused(xlsx_bytes([header, ["x"]]), "a.xlsx", "once unpacked")
        with mock.patch.object(file_reader, "MAX_SCANNED_ROWS", 3):
            self.refused(csv_bytes([header, ["x"], [""], [""], [""]]), "a.csv", "at most 1,000")
            self.refused(xlsx_bytes([header, ["x"], [""], [""], ["y"]]), "a.xlsx", "at most 1,000")

    def test_a_file_must_be_sent_as_form_data(self) -> None:
        self.assertEqual(self.post(CREATE, {"file": "Company\nx"}).status_code, 415)
        response = self.client.post(reverse(CREATE), {}, format="multipart")
        self.assertEqual(response.status_code, 400)
        self.assertIn("file", self.errors(response))


class MappingTests(ImportTestCase):
    def test_a_mapping_is_saved_without_its_blank_entries_and_replaces_the_one_before(self) -> None:
        batch_id = self.mapped(FULL)
        response = self.put(MAPPING, {"batch_id": batch_id, "mapping": {"company_name": "Company", "website": "", "note": None}})
        self.assertEqual(response.json()["data"]["mapping"], {"company_name": "Company"})
        self.assertEqual(ImportBatch.objects.get(pk=batch_id).mapping, {"company_name": "Company"})

    def test_every_problem_of_a_mapping_is_reported_and_nothing_is_saved(self) -> None:
        batch_id = self.upload(FULL)
        response = self.put(MAPPING, {"batch_id": batch_id, "mapping": {"website": "Nowhere", "hs_code": "HS code"}})
        self.assertEqual(response.status_code, 400)
        for text in ("Unknown field: hs_code", "no column named 'Nowhere'", "Map a column to company_name"):
            self.assertIn(text, self.errors(response))
        self.assertEqual(ImportBatch.objects.get(pk=batch_id).mapping, {})

    def test_a_profile_field_needs_the_dictionary(self) -> None:
        batch_id = self.upload(FULL)
        FieldDefinition.objects.filter(field_key="internal.opportunity_stage").update(dictionary_status=DictionaryStatus.DEPRECATED)
        response = self.put(MAPPING, {"batch_id": batch_id, "mapping": {"company_name": "Company", "stage": "Stage"}})
        self.assertEqual(response.status_code, 400)
        self.assertIn("stage cannot be saved", self.errors(response))

    def test_a_field_that_refuses_user_entry_cannot_be_mapped(self) -> None:
        batch_id = self.upload(FULL)
        FieldDefinition.objects.filter(field_key="company.business_model").update(allow_user_entry=False)
        response = self.put(MAPPING, {"batch_id": batch_id, "mapping": {"company_name": "Company", "buyer_type": "Buyer type"}})
        self.assertEqual(response.status_code, 400)
        self.assertIn("does not accept user entry", self.errors(response))


class ReviewTests(ImportTestCase):
    def test_rows_cannot_be_reviewed_or_run_before_a_mapping(self) -> None:
        batch_id = self.upload(FULL)
        for response in (self.get(ROWS, batch_id=batch_id), self.put(RUN, {"batch_id": batch_id})):
            self.assertEqual((response.status_code, response.json()["message"]), (409, "Save a column mapping first"))

    def test_a_good_row_is_ready_with_its_values_by_column(self) -> None:
        found = self.review(self.mapped(FULL))[0]
        self.assertEqual((found["rowNumber"], found["state"], found["errors"], found["duplicate"], found["companyId"]),
                         (2, "READY", [], None, None))
        self.assertEqual(found["values"], dict(zip(HEADER, FULL)))

    def test_each_wrong_value_is_named_on_its_field(self) -> None:
        cases = (
            ({"Company": "", "Country": "SE"}, "company_name", "required"),  # a row with nothing at all is skipped on upload
            ({"Company": "x" * 256}, "company_name", "255"),
            ({"Website": "not a site"}, "website", "website"),
            ({"Country": "Narnia"}, "country", "Unknown country"),
            ({"Title": "Buyer"}, "contact_name", "needs a name"),
            ({"Contact name": "Sam Sample", "Email": "nope"}, "contact_email", "valid email"),
            ({"Contact name": "Sam Sample", "Phone": "1" * 51}, "contact_phone", "50"),
            ({"Category": "x" * 256}, "product_category", "255"),
            ({"Stage": "banana"}, "stage", "Allowed stages"),
            ({"Value": "-1"}, "opportunity_value", "negative"),
            ({"Value": "12,000"}, "opportunity_value", "decimal"),
            ({"Probability": "500"}, "probability", "between 0 and 100"),
            ({"Probability": "high"}, "probability", "number"),
            ({"Probability": "nan"}, "probability", "number"),
            ({"Order date": "01/03/2027"}, "expected_order_date", "2026-12-31"),
            ({"Notes": "x" * 5001}, "note", "5000"),
        )
        rows = [row(**{"Company": f"Company {n}", **values}) for n, (values, _, _) in enumerate(cases)]
        found = self.review(self.mapped(*rows))
        for (values, field, message), checked in zip(cases, found):
            with self.subTest(values=str(values)[:60]):
                self.assertEqual(checked["state"], "ERROR")
                self.assertEqual({error["field"] for error in checked["errors"]}, {field}, checked["errors"])
                self.assertIn(message, checked["errors"][0]["message"])

    def test_countries_by_name_or_code(self) -> None:
        batch_id = self.mapped(named("A", Country="united kingdom"), named("B", Country="UK"), named("C", Country="se"))
        data = self.run_import(batch_id)
        self.assertEqual(data["importedCount"], 3)
        self.assertEqual(list(Company.objects.order_by("display_name").values_list("country_code", flat=True)), ["GB", "GB", "SE"])

    def test_likely_duplicates_of_existing_companies_and_of_earlier_rows(self) -> None:
        site = self.make_company("Old Name", primary_domain="example-home.example")
        by_name = self.make_company("Nordic Nest", country_code="SE")
        gone = self.make_company("Deleted Co", primary_domain="gone.example")
        Company.remove(gone.pk)
        found = self.review(self.mapped(
            named("New Name", Website="WWW.Example-Home.example"), named("NORDIC  nest", Country="Sweden"),
            named("Nordic Nest", Country="NO"), named("Fresh", Website="fresh.example"), named("Other", Website="fresh.example"),
            named("Deleted Co", Website="gone.example"), named("fresh"), named("Broken", Website="fresh.example", Country="Narnia"),
        ))
        self.assertEqual([r["state"] for r in found],
                         ["DUPLICATE", "DUPLICATE", "READY", "READY", "DUPLICATE", "READY", "DUPLICATE", "ERROR"])
        self.assertEqual(found[0]["duplicate"], {"reason": "SAME_WEBSITE", "companyId": site.pk, "rowNumber": None})
        self.assertEqual(found[1]["duplicate"], {"reason": "SAME_NAME_AND_COUNTRY", "companyId": by_name.pk, "rowNumber": None})
        self.assertEqual(found[4]["duplicate"], {"reason": "SAME_WEBSITE", "companyId": None, "rowNumber": 5})
        self.assertEqual(found[6]["duplicate"], {"reason": "SAME_NAME_AND_COUNTRY", "companyId": None, "rowNumber": 5})

    def test_a_row_with_errors_does_not_make_a_later_row_a_duplicate(self) -> None:
        found = self.review(self.mapped(named("Broken", Website="x.example", Country="Narnia"), named("Broken", Website="x.example")))
        self.assertEqual([(r["state"], r["duplicate"]) for r in found], [("ERROR", None), ("READY", None)])

    def test_rows_filter_by_state_sort_and_page(self) -> None:
        batch_id = self.mapped(named("A"), row(Website="a.example"), named("B"))
        self.assertEqual([r["rowNumber"] for r in self.review(batch_id, state="READY")], [2, 4])
        self.assertEqual([r["rowNumber"] for r in self.review(batch_id, sort_order="desc", sort_by="rowNumber")], [4, 3, 2])
        self.assertEqual(len(self.review(batch_id, state="")), 3)
        page = self.get(ROWS, batch_id=batch_id, limit=2, page_num=2, values="rowNumber,state").json()["data"]
        self.assertEqual((page["data"], page["totalCount"]), ([{"rowNumber": 4, "state": "READY"}], 3))
        for query in ({"state": "GOOD"}, {"sort_by": "state"}, {"sort_by": "password"}, {"filter_key": "state"}, {"search_key": "A"}):
            with self.subTest(query=query):
                self.assertEqual(self.get(ROWS, batch_id=batch_id, **query).status_code, 400)


class RunTests(ImportTestCase):
    def test_a_row_becomes_a_company_with_its_contact_values_and_note(self) -> None:
        batch_id = self.mapped(FULL)
        self.assertEqual(self.counts(self.run_import(batch_id)), ("PROCESSED", 1, 0, 0))
        company = Company.objects.get()
        self.assertEqual((company.display_name, company.primary_domain, company.country_code, company.entity_kind),
                         ("Example Home AB", "example-home.example", "SE", "UNRESOLVED"))
        self.assertEqual((company.owner_id, company.created_by_id, company.identity_confidence), (self.user.pk, self.user.pk, None))
        contact = Contact.objects.get()
        self.assertEqual((contact.company_id, contact.full_name, contact.job_title, contact.email, contact.phone),
                         (company.pk, "Dana Importperson", "Buyer", "dana@example-home.example", "+46 8 123 456"))
        self.assertEqual((contact.verification_status, contact.created_by_id), (VerificationStatus.USER_PROVIDED, self.user.pk))
        record = IntakeRecord.objects.get()
        expected = {"product.primary_product_category": "Cushion covers", "company.business_model": "Retailer",
                    "internal.opportunity_stage": "Quotation", "internal.opportunity_value": "12000.50",
                    "internal.opportunity_probability": 60, "internal.expected_order_date": "2027-03-01"}
        for key, value in expected.items():
            with self.subTest(field=key):
                field = self.value(company, key)
                self.assertEqual((field.value, field.verification_status), (value, VerificationStatus.USER_PROVIDED))
                claim = EvidenceClaim.objects.get(company=company, field_definition__field_key=key)
                self.assertEqual((claim.entered_by_id, claim.intake_id, claim.source_type), (self.user.pk, record.pk, "USER_ENTRY"))
        note = Note.objects.get()
        self.assertEqual((note.company_id, note.content, note.created_by_id), (company.pk, "Met at a fair", self.user.pk))
        self.assertEqual((record.company_id, record.extraction_status), (company.pk, ExtractionStatus.DONE))
        self.assertEqual(json.loads(record.raw_text), FULL)  # the upload itself is never rewritten
        found = self.review(batch_id)[0]
        self.assertEqual((found["state"], found["companyId"]), ("IMPORTED", company.pk))

    def test_only_what_is_mapped_is_saved(self) -> None:
        self.run_import(self.mapped(FULL, mapping={"company_name": "Company"}))
        self.assertEqual(Company.objects.count(), 1)
        self.assertFalse(Contact.objects.exists() or Note.objects.exists())
        # the only value saved is the lead source every imported company gets
        self.assertEqual(list(EvidenceClaim.objects.values_list("field_definition__field_key", "value")), [("internal.lead_source", "IMPORT")])
        self.assertIsNone(Company.objects.get().primary_domain)

    def test_an_imported_company_gets_the_lead_source_import_unless_the_file_names_one(self) -> None:
        batch_id = self.upload(["Plain Co", ""], ["Named Co", "REFERRAL"], ["Blank Co", ""], header=["Company", "Lead source"])
        self.assertEqual(self.put(MAPPING, {"batch_id": batch_id, "mapping": {"company_name": "Company", "lead_source": "Lead source"}}).status_code, 200)
        self.assertEqual(self.counts(self.run_import(batch_id)), ("PROCESSED", 3, 0, 0))
        found = {name: self.value(Company.objects.get(display_name=name), "internal.lead_source") for name in ("Plain Co", "Named Co", "Blank Co")}
        self.assertEqual({name: (field.value, field.verification_status) for name, field in found.items()},
                         {"Plain Co": ("IMPORT", VerificationStatus.USER_PROVIDED), "Named Co": ("REFERRAL", VerificationStatus.USER_PROVIDED),
                          "Blank Co": ("IMPORT", VerificationStatus.USER_PROVIDED)})
        claim = EvidenceClaim.objects.get(company__display_name="Plain Co")
        self.assertEqual((claim.entered_by_id, claim.source_type), (self.user.pk, "USER_ENTRY"))

    def test_a_lead_source_column_is_suggested_and_a_value_not_on_the_list_is_a_row_error(self) -> None:
        batch_id = self.upload(["Bad Co", "Newspaper"], header=["Company", "Lead source"])
        self.assertEqual(self.get(GET, batch_id=batch_id).json()["data"]["suggestedMapping"].get("lead_source"), "Lead source")
        self.put(MAPPING, {"batch_id": batch_id, "mapping": {"company_name": "Company", "lead_source": "Lead source"}})
        [found] = self.review(batch_id)
        self.assertEqual(found["state"], "ERROR")
        self.assertEqual([error["field"] for error in found["errors"]], ["lead_source"])
        self.assertEqual(self.counts(self.run_import(batch_id)), ("PROCESSED", 0, 1, 0))

    def test_without_the_dictionary_field_an_import_saves_no_lead_source(self) -> None:
        FieldDefinition.objects.filter(field_key="internal.lead_source").delete()
        self.assertEqual(self.counts(self.run_import(self.mapped(FULL, mapping={"company_name": "Company"}))), ("PROCESSED", 1, 0, 0))
        self.assertFalse(EvidenceClaim.objects.exists())

    def test_bad_and_duplicate_rows_are_skipped_and_existing_companies_are_left_alone(self) -> None:
        old = self.make_company("Old Co", primary_domain="old.example")
        before = Company.objects.values().get(pk=old.pk)
        batch_id = self.mapped(named("Copy", Website="old.example", Category="Rugs"), row(Website="x.example"), named("Good"))
        self.assertEqual(self.counts(self.run_import(batch_id)), ("PROCESSED", 1, 2, 0))
        self.assertEqual(Company.objects.count(), 2)
        self.assertEqual(Company.objects.values().get(pk=old.pk), before)
        self.assertFalse(EvidenceClaim.objects.filter(company=old).exists())
        found = self.review(batch_id)
        self.assertEqual([r["state"] for r in found], ["SKIPPED_DUPLICATE", "SKIPPED_ERROR", "IMPORTED"])
        self.assertEqual(found[0]["duplicate"]["companyId"], old.pk)
        self.assertEqual(found[1]["errors"][0]["field"], "company_name")
        self.assertEqual([r["rowNumber"] for r in self.review(batch_id, state="SKIPPED_ERROR")], [3])

    def test_a_duplicate_is_imported_when_its_row_is_asked_for_and_an_error_never_is(self) -> None:
        self.make_company("Old Co", primary_domain="old.example")
        batch_id = self.mapped(named("Copy", Website="old.example"), row(Website="x.example"), named("Twin"), named("Twin"))
        data = self.run_import(batch_id, include_duplicate_rows=[2, 3])
        self.assertEqual(self.counts(data), ("PROCESSED", 2, 2, 0))
        self.assertEqual(sorted(Company.objects.values_list("display_name", flat=True)), ["Copy", "Old Co", "Twin"])

    def test_a_row_number_that_is_not_in_the_file_is_refused_before_anything_runs(self) -> None:
        batch_id = self.mapped(named("A"))
        response = self.put(RUN, {"batch_id": batch_id, "include_duplicate_rows": [9]})
        self.assertEqual(response.status_code, 400)
        self.assertIn("no row 9", self.errors(response))
        self.assertFalse(Company.objects.exists())

    def test_an_import_runs_once_and_is_then_fixed(self) -> None:
        batch_id = self.mapped(named("A"))
        self.run_import(batch_id)
        for response in (self.put(RUN, {"batch_id": batch_id}), self.put(MAPPING, {"batch_id": batch_id, "mapping": MAPPED}),
                         self.delete(DELETE, batch_id=batch_id)):
            self.assertEqual((response.status_code, response.json()["message"]), (409, "This import has already been run"))
        self.assertEqual(Company.objects.count(), 1)

    def test_no_research_is_started_for_imported_companies(self) -> None:
        with mock.patch("tradepilot_apps.research.services.trigger.ResearchTrigger.company_created") as started:
            with self.captureOnCommitCallbacks(execute=True):
                self.run_import(self.mapped(FULL))
        started.assert_not_called()
        self.assertFalse(ResearchRun.objects.exists())

    def test_one_row_that_fails_leaves_nothing_of_itself_and_the_others_are_imported(self) -> None:
        batch_id = self.mapped(named("A", Notes="fine"), named("Secret Failing Co", Notes="boom"), named("C"))
        real = Note.create

        def failing(company_id, content, *args, **kwargs):
            if content == "boom":
                raise RuntimeError("boom about Secret Failing Co")
            return real(company_id, content, *args, **kwargs)

        with mock.patch.object(Note, "create", side_effect=failing):
            with self.assertLogs("tradepilot_apps.intake", level=logging.INFO) as logged:
                data = self.run_import(batch_id)
        self.assertEqual(self.counts(data), ("PROCESSED", 2, 0, 1))
        self.assertEqual(sorted(Company.objects.values_list("display_name", flat=True)), ["A", "C"])
        failed = self.review(batch_id, state="FAILED")[0]
        self.assertEqual((failed["rowNumber"], failed["companyId"], failed["errors"][0]["message"]),
                         (3, None, "This row could not be imported"))
        text = "\n".join(logged.output)
        self.assertIn("RuntimeError", text)
        self.assertNotIn("Secret", text)

    def test_an_interrupted_run_is_continued_and_no_row_is_imported_twice(self) -> None:
        batch_id = self.mapped(named("A"), named("B"), named("C"))
        real = Importer._import_row
        calls = []

        def cut_off(*args, **kwargs):
            calls.append(1)
            if len(calls) == 2:
                raise KeyboardInterrupt
            return real(*args, **kwargs)

        with mock.patch.object(Importer, "_import_row", side_effect=cut_off):
            with self.assertRaises(KeyboardInterrupt):
                Importer.run(batch_id, self.user.pk, [])
        self.assertEqual(ImportBatch.objects.get(pk=batch_id).status, BatchStatus.PENDING)
        self.assertEqual([r["state"] for r in self.review(batch_id)], ["IMPORTED", "READY", "READY"])
        for response in (self.delete(DELETE, batch_id=batch_id), self.put(MAPPING, {"batch_id": batch_id, "mapping": MAPPED})):
            self.assertEqual(response.status_code, 409)
        self.assertEqual(self.counts(self.run_import(batch_id)), ("PROCESSED", 3, 0, 0))
        self.assertEqual(sorted(Company.objects.values_list("display_name", flat=True)), ["A", "B", "C"])

    def test_an_import_stays_open_while_a_row_is_still_waiting(self) -> None:
        batch_id = self.mapped(named("A"))
        with mock.patch.object(Importer, "_import_row"):  # as when the row is left to someone else
            self.assertEqual(self.counts(self.run_import(batch_id)), ("PENDING", 0, 0, 0))

    def test_recording_a_failure_never_overwrites_what_another_run_did(self) -> None:
        batch_id = self.mapped(named("A"))

        def taken_then_failing(record, *args, **kwargs):
            IntakeRecord.objects.filter(pk=record.pk).update(
                extraction_status=ExtractionStatus.DONE, extracted={"rowNumber": 2, "outcome": "IMPORTED"})
            raise RuntimeError("locked")

        with mock.patch.object(Importer, "_import_row", side_effect=taken_then_failing):
            with self.assertLogs("tradepilot_apps.intake", level=logging.ERROR):
                self.assertEqual(self.counts(self.run_import(batch_id)), ("PROCESSED", 1, 0, 0))

    def test_a_row_taken_by_another_run_is_not_imported_again(self) -> None:
        batch_id = self.mapped(named("A"))
        batch = ImportBatch.objects.get(pk=batch_id)
        reviewed = Importer._review(batch)
        IntakeRecord.objects.update(extraction_status=ExtractionStatus.DONE, extracted={"rowNumber": 2, "outcome": "IMPORTED"})
        Importer._import_row(*reviewed[0], False, {}, owner=self.user, person=self.user)
        self.assertFalse(Company.objects.exists())


class AccessTests(ImportTestCase):
    def test_only_the_uploader_a_manager_or_an_admin_can_see_or_use_an_upload(self) -> None:
        batch_id = self.mapped(named("A"))
        self.sign_in_as("other.sales@example.com")
        for response in (self.get(GET, batch_id=batch_id), self.get(ROWS, batch_id=batch_id), self.put(RUN, {"batch_id": batch_id}),
                         self.put(MAPPING, {"batch_id": batch_id, "mapping": MAPPED}), self.delete(DELETE, batch_id=batch_id)):
            self.assertEqual(response.status_code, 403, response.content)
        self.assertEqual(self.get(LIST).json()["data"]["data"], [])
        for email in ("manager@example.com", "admin@example.com"):
            self.sign_in_as(email)
            self.assertEqual(self.get(GET, batch_id=batch_id).status_code, 200)
            self.assertEqual(len(self.get(LIST).json()["data"]["data"]), 1)

    def test_a_manager_running_someones_upload_leaves_the_companies_theirs(self) -> None:
        batch_id = self.mapped(FULL)
        self.sign_in_as("manager@example.com")
        self.run_import(batch_id)
        company = Company.objects.get()
        self.assertEqual((company.owner_id, company.created_by_id), (self.user.pk, self.user.pk))
        self.assertEqual((Contact.objects.get().created_by_id, Note.objects.get().created_by_id), (self.manager.pk, self.manager.pk))

    def test_an_upload_of_a_deactivated_person_is_not_run(self) -> None:
        batch_id = self.mapped(named("A"))
        User.objects.filter(pk=self.user.pk).update(is_active=False)
        self.sign_in_as("manager@example.com")
        response = self.put(RUN, {"batch_id": batch_id})
        self.assertEqual(response.status_code, 409)
        self.assertFalse(Company.objects.exists())

    def test_cancelling_removes_the_stored_rows(self) -> None:
        batch_id = self.mapped(FULL)
        keep = self.upload(named("K"))
        self.assertEqual(self.delete(DELETE, batch_id=batch_id).status_code, 200)
        self.assertEqual(list(ImportBatch.objects.values_list("pk", flat=True)), [keep])
        self.assertEqual(IntakeRecord.objects.count(), 1)
        self.assertEqual(self.get(GET, batch_id=batch_id).status_code, 404)

    def test_the_history_lists_filters_and_trims(self) -> None:
        first = self.mapped(named("A"))
        self.run_import(first)
        second = self.upload(named("B"))
        data = self.get(LIST).json()["data"]
        self.assertEqual(([b["batchId"] for b in data["data"]], data["totalCount"]), ([second, first], 2))
        self.assertEqual([b["batchId"] for b in self.get(LIST, filter_key="status", filter_value="PROCESSED").json()["data"]["data"]], [first])
        self.assertEqual(self.get(LIST, search_key="nothing").json()["data"]["data"], [])
        self.assertEqual(self.get(GET, batch_id=second, values="status,suggestedMapping").json()["data"],
                         {"status": "PENDING", "suggestedMapping": MAPPED})
        self.assertEqual(self.get(GET, batch_id=second, values="status").json()["data"], {"status": "PENDING"})
        self.assertEqual(self.get(GET, batch_id=second, values="suggestedMapping").json()["data"], {"suggestedMapping": MAPPED})

    def test_nothing_in_the_file_reaches_the_log(self) -> None:
        with self.assertLogs(level=logging.DEBUG) as logged:
            response = self.send(csv_bytes([HEADER, FULL]), "Dana Importperson list.csv")
            batch_id = response.json()["data"]["batchId"]
            self.put(MAPPING, {"batch_id": batch_id, "mapping": MAPPED})
            self.review(batch_id)
            self.run_import(batch_id)
        text = "\n".join(logged.output)
        for secret in ("Dana", "Importperson", "Example Home", "example-home", "123 456", "Met at a fair"):
            self.assertNotIn(secret, text)


class ErasureTests(ImportTestCase):
    """`erase_person` scans every text column, so the stored rows of an upload are covered by it."""

    def erase(self) -> None:
        erasure.erase(erasure.build_target("Dana Importperson", "dana@example-home.example", "+46 8 123 456"), self.admin)

    def stored(self) -> str:
        return " ".join(f"{r.raw_text} {json.dumps(r.extracted)}" for r in IntakeRecord.objects.all()).lower()

    def test_an_erasure_reaches_the_rows_of_uploads_run_or_not(self) -> None:
        done = self.mapped(FULL)
        self.run_import(done)
        waiting = self.mapped(named("Another", **{"Contact name": "Dana Importperson", "Email": "dana@example-home.example"}))
        self.assertIn("importperson", self.stored())
        self.erase()
        for secret in ("importperson", "dana@", "123 456"):
            self.assertNotIn(secret, self.stored())
        self.assertEqual(self.review(done)[0]["state"], "IMPORTED")
        found = self.review(waiting)[0]  # still readable as a row, but not importable
        self.assertEqual(found["state"], "ERROR")
        self.assertIn("erased", found["errors"][0]["message"])
        self.assertEqual(self.run_import(waiting)["importedCount"], 0)

    def test_a_row_an_erasure_made_unreadable_is_an_error_not_a_crash(self) -> None:
        batch_id = self.mapped(named("A"))
        IntakeRecord.objects.update(raw_text="[erased]")
        found = self.review(batch_id)[0]
        self.assertEqual((found["state"], found["values"], found["errors"][0]["message"]),
                         ("ERROR", {}, "This stored row can no longer be read"))
        self.assertEqual(self.counts(self.run_import(batch_id)), ("PROCESSED", 0, 1, 0))
        self.assertEqual(self.review(batch_id)[0]["values"], {})

    def test_a_later_upload_does_not_bring_an_erased_person_back(self) -> None:
        self.run_import(self.mapped(FULL))
        self.erase()
        for values in ({"Contact name": "dana importperson"}, {"Contact name": "Someone Else", "Email": "Dana@Example-Home.example"}):
            with self.subTest(values=values):
                found = self.review(self.mapped(named("Again", **values)))[0]
                self.assertEqual(found["state"], "ERROR")
                self.assertIn("erased on request", found["errors"][0]["message"])
