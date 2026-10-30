from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError, transaction
from django.db.models import ProtectedError
from django.test import override_settings
from django.urls import reverse

from tradepilot_apps.evidence.tests.base import EvidenceTestCase
from tradepilot_apps.intake.models import BatchStatus, ExtractionStatus, ImportBatch, IntakeRecord
from tradepilot_apps.intake.validators import validate_upload


class ImportBatchTests(EvidenceTestCase):
    def test_defaults(self) -> None:
        batch = ImportBatch.objects.create(file_name="prospects.csv", created_by=self.sales)
        self.assertEqual((batch.status, batch.row_count), (BatchStatus.PENDING, 0))
        self.assertIsNotNone(batch.created_at)
        self.assertIsNotNone(batch.updated_at)
        self.assertEqual(str(batch), "prospects.csv (PENDING)")

    def test_row_count_cannot_be_negative(self) -> None:
        batch = ImportBatch.objects.create(file_name="prospects.csv", created_by=self.sales)
        with self.assertRaises(IntegrityError), transaction.atomic():
            ImportBatch.objects.filter(pk=batch.pk).update(row_count=-1)

    def test_the_creator_is_protected_from_deletion(self) -> None:
        ImportBatch.objects.create(file_name="prospects.csv", created_by=self.other_sales)
        with self.assertRaises(ProtectedError):
            self.other_sales.delete()


class IntakeRecordTests(EvidenceTestCase):
    def make(self, **fields) -> IntakeRecord:
        return IntakeRecord.objects.create(**{"input_type": "SALES_NOTES", "submitted_by": self.sales, **fields})

    def test_raw_text_is_kept_exactly_as_given(self) -> None:
        text = "  Met  Example Co at the fair.\n  Wants 500 units.  "
        self.assertEqual(self.make(raw_text=text).raw_text, text)

    def test_a_record_needs_text_or_a_file(self) -> None:
        for empty in (None, "", "   "):
            with self.subTest(raw_text=empty), self.assertRaises(IntegrityError), transaction.atomic():
                self.make(raw_text=empty)
        record = self.make(raw_text=None, file=SimpleUploadedFile("card.png", b"\x89PNG"))
        self.assertTrue(record.file.name.endswith(".png"))

    def test_defaults_and_optional_links(self) -> None:
        record = self.make(raw_text="hello")
        self.assertEqual(record.extraction_status, ExtractionStatus.PENDING)
        self.assertIsNone(record.company)
        self.assertIsNone(record.batch)
        self.assertIsNone(record.extracted)
        self.assertIsNone(record.research_objective)
        self.assertIsNotNone(record.updated_at)

    def test_it_can_point_at_a_company_and_a_batch(self) -> None:
        batch = ImportBatch.objects.create(file_name="p.csv", created_by=self.sales)
        record = self.make(raw_text="row 1", company=self.company, batch=batch, input_type="IMPORT_ROW", research_objective="  Who buys?  ")
        self.assertEqual(record.research_objective, "Who buys?")
        self.assertEqual(list(batch.records.all()), [record])
        with self.assertRaises(ProtectedError):
            batch.delete()

    def test_extraction_results_are_stored_beside_the_untouched_input(self) -> None:
        record = self.make(raw_text="original")
        record.extracted = {"company": "Example Co"}
        record.extraction_status = ExtractionStatus.DONE
        record.save()
        record.refresh_from_db()
        self.assertEqual((record.raw_text, record.extracted["company"]), ("original", "Example Co"))


class UploadValidationTests(EvidenceTestCase):
    def test_allowed_types_pass(self) -> None:
        for name in ("card.PNG", "doc.pdf", "rows.csv", "rows.xlsx", "notes.txt", "photo.jpeg"):
            validate_upload(SimpleUploadedFile(name, b"x"))

    def test_other_types_are_refused(self) -> None:
        for name in ("run.exe", "page.html", "script.js", "noextension", "archive.zip"):
            with self.subTest(name=name), self.assertRaises(ValidationError):
                validate_upload(SimpleUploadedFile(name, b"x"))

    def test_the_size_cap_comes_from_configuration(self) -> None:
        validate_upload(SimpleUploadedFile("big.pdf", b"x" * (10 * 1024 * 1024)))
        with self.assertRaises(ValidationError):
            validate_upload(SimpleUploadedFile("big.pdf", b"x" * (10 * 1024 * 1024 + 1)))

    def test_the_model_runs_the_validator_on_clean(self) -> None:
        record = IntakeRecord(input_type="PDF_DOCUMENT", submitted_by=self.sales, file=SimpleUploadedFile("evil.exe", b"x"))
        with self.assertRaises(ValidationError):
            record.full_clean(exclude=["submitted_by"])


class IntakeAdminTests(EvidenceTestCase):
    def test_the_list_does_not_show_raw_text(self) -> None:
        IntakeRecord.objects.create(input_type="SALES_NOTES", raw_text="Call Jane on 555-0100", submitted_by=self.sales)
        self.client.force_login(self.admin)
        page = self.client.get(reverse("admin:intake_intakerecord_changelist")).content.decode()
        self.assertIn("SALES_NOTES", page)
        self.assertNotIn("555-0100", page)
