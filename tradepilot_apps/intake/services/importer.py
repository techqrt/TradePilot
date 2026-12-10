"""Importing a file of companies: upload (rows stored as given), map columns, review, run.

Each row is imported in its own transaction and claimed first, so a run that is interrupted can be run again and a row is
never imported twice. A row creates a company owned by the person who uploaded the file, with an optional contact,
user-provided profile values and a note. Existing companies are never changed and no research is started."""

import json
import logging

from django.db import transaction
from django.utils import timezone

from tradepilot.constants import Constants
from tradepilot_apps.accounts.models import User
from tradepilot_apps.accounts.permissions import MANAGER_ROLES
from tradepilot_apps.common.exceptions import BusinessRuleError, ForbiddenError, NotFoundError, ValidationErrors
from tradepilot_apps.companies.models import Company, Contact
from tradepilot_apps.evidence.services.profile_service import ProfileService
from tradepilot_apps.intake.models import BatchStatus, ExtractionStatus, ImportBatch, InputType, IntakeRecord
from tradepilot_apps.intake.services.file_reader import read_table
from tradepilot_apps.intake.services.import_fields import IMPORTED_LEAD_SOURCE, LEAD_SOURCE, checked_mapping, definitions_for
from tradepilot_apps.intake.services.row_check import CheckedRow, Duplicates, check_row, stored_cells
from tradepilot_apps.notes_actions.models import Note

logger = logging.getLogger(__name__)

# Where a row stands: before the run READY, ERROR or DUPLICATE; after it one of the others.
READY, ERROR, DUPLICATE = "READY", "ERROR", "DUPLICATE"
IMPORTED, SKIPPED_ERROR, SKIPPED_DUPLICATE, FAILED = "IMPORTED", "SKIPPED_ERROR", "SKIPPED_DUPLICATE", "FAILED"
ROW_STATES = (READY, ERROR, DUPLICATE, IMPORTED, SKIPPED_ERROR, SKIPPED_DUPLICATE, FAILED)


class Importer:
    @staticmethod
    def upload(upload, user_id: int) -> ImportBatch:
        columns, rows = read_table(upload)
        with transaction.atomic():
            batch = ImportBatch.objects.create(
                file_name=(upload.name or "")[-255:], row_count=len(rows), columns=columns, created_by_id=user_id)
            IntakeRecord.objects.bulk_create([
                IntakeRecord(batch=batch, input_type=InputType.IMPORT_ROW, raw_text=json.dumps(cells, ensure_ascii=False),
                             extracted={"rowNumber": number}, submitted_by_id=user_id)
                for number, cells in rows
            ])
        return batch

    @staticmethod
    def batch_for(batch_id: int, user_id: int) -> ImportBatch:
        """The upload, for the person who made it, a MANAGER or an ADMIN."""
        batch = ImportBatch.objects.filter(pk=batch_id).first()
        if batch is None:
            raise NotFoundError(Constants.import_not_found)
        user = User.get_active(user_id)
        if user is None or not (batch.created_by_id == user.user_id or user.role in MANAGER_ROLES):
            raise ForbiddenError(Constants.only_manager_or_creator)
        return batch

    @staticmethod
    def save_mapping(batch_id: int, mapping: dict, user_id: int) -> ImportBatch:
        batch = Importer.batch_for(batch_id, user_id)
        Importer._assert_not_started(batch)
        batch.mapping = checked_mapping(mapping, batch.columns)
        batch.save()
        return batch

    @staticmethod
    def delete(batch_id: int, user_id: int) -> None:
        """Cancels an upload nothing was imported from; its stored rows are removed for good."""
        batch = Importer.batch_for(batch_id, user_id)
        with transaction.atomic():
            Importer._assert_not_started(batch)
            batch.records.all().delete()
            batch.delete()

    @staticmethod
    def _assert_not_started(batch: ImportBatch) -> None:
        if batch.status != BatchStatus.PENDING or batch.records.exclude(extraction_status=ExtractionStatus.PENDING).exists():
            raise BusinessRuleError(Constants.import_already_run)

    @staticmethod
    def rows(batch: ImportBatch) -> list[dict]:
        """Every row with where it stands. Rows not yet run are checked against the saved mapping and today's companies."""
        if not batch.mapping:
            raise BusinessRuleError(Constants.import_needs_mapping)
        return [Importer._row(batch, record, checked, duplicate) for record, checked, duplicate in Importer._review(batch)]

    @staticmethod
    def _review(batch: ImportBatch) -> list[tuple[IntakeRecord, CheckedRow | None, dict | None]]:
        definitions = definitions_for(batch.mapping)
        duplicates = Duplicates()
        reviewed = []
        for record in batch.records.order_by("intake_id"):
            if record.extraction_status != ExtractionStatus.PENDING:
                reviewed.append((record, None, None))
                continue
            checked = check_row(stored_cells(record.raw_text, len(batch.columns)), batch.columns, batch.mapping, definitions)
            reviewed.append((record, checked, duplicates.check(checked, Importer._row_number(record))))
        return reviewed

    @staticmethod
    def _row_number(record: IntakeRecord) -> int | None:
        number = (record.extracted or {}).get("rowNumber")
        return number if isinstance(number, int) else None

    @staticmethod
    def _row(batch: ImportBatch, record: IntakeRecord, checked: CheckedRow | None, duplicate: dict | None) -> dict:
        stored = record.extracted or {}
        cells = stored_cells(record.raw_text, len(batch.columns))
        if checked is None:
            state, errors, duplicate = stored.get("outcome", FAILED), stored.get("errors", []), stored.get("duplicate")
        else:
            state = ERROR if checked.errors else DUPLICATE if duplicate else READY
            errors = checked.errors
        return {
            "row_id": record.intake_id, "row_number": Importer._row_number(record), "state": state,
            "values": dict(zip(batch.columns, cells)) if cells is not None else {},
            "errors": errors, "duplicate": duplicate, "company_id": record.company_id,
        }

    @staticmethod
    def run(batch_id: int, user_id: int, include_duplicate_rows: list[int]) -> ImportBatch:
        batch = Importer.batch_for(batch_id, user_id)
        if batch.status != BatchStatus.PENDING:
            raise BusinessRuleError(Constants.import_already_run)
        if not batch.mapping:
            raise BusinessRuleError(Constants.import_needs_mapping)
        batch.mapping = checked_mapping(batch.mapping, batch.columns)  # the dictionary may have changed since it was saved
        creator = User.get_active(batch.created_by_id)
        if creator is None:
            raise BusinessRuleError(Constants.import_creator_inactive)
        person = User.get_active(user_id)
        reviewed = Importer._review(batch)
        unknown = set(include_duplicate_rows) - {Importer._row_number(record) for record, _, _ in reviewed}
        if unknown:
            raise ValidationErrors([{"include_duplicate_rows": [f"The file has no row {min(unknown)}"]}])
        definitions = definitions_for([*batch.mapping, LEAD_SOURCE])  # the lead source is filled even when not mapped
        for record, checked, duplicate in reviewed:
            if checked is None:
                continue  # done by an earlier run
            wanted = Importer._row_number(record) in include_duplicate_rows
            try:
                Importer._import_row(record, checked, duplicate, wanted, definitions, owner=creator, person=person)
            except Exception as error:  # noqa: BLE001 - one bad row must not stop the others
                # The type only: the message of a database or validation error can repeat what the row says.
                logger.error("Import row failed: batch_id=%s row_id=%s error=%s", batch.pk, record.pk, type(error).__name__)
                Importer._finish_row(record, FAILED, ExtractionStatus.FAILED, only_if_pending=True,
                                     errors=[{"field": None, "message": Constants.import_row_failed}])
        return Importer._close(batch)

    @staticmethod
    def _import_row(record, checked, duplicate, wanted: bool, definitions: dict, *, owner, person) -> None:
        with transaction.atomic():
            claimed = IntakeRecord.objects.filter(pk=record.pk, extraction_status=ExtractionStatus.PENDING).update(
                extraction_status=ExtractionStatus.DONE, updated_at=timezone.now())
            if not claimed:
                return  # another run took this row
            if checked.errors:
                Importer._finish_row(record, SKIPPED_ERROR, ExtractionStatus.FAILED, errors=checked.errors)
                return
            if duplicate and not wanted:
                Importer._finish_row(record, SKIPPED_DUPLICATE, ExtractionStatus.DONE, duplicate=duplicate)
                return
            company = Company.create(checked.name, owner.user_id, owner_id=owner.user_id, **checked.company)
            record.company = company
            if checked.contact:
                details = dict(checked.contact)
                Contact.create(company.pk, details.pop("full_name"), person.user_id, **details)
            profile = dict(checked.profile)
            if LEAD_SOURCE in definitions:
                profile.setdefault(LEAD_SOURCE, IMPORTED_LEAD_SOURCE)
            for name, value in profile.items():
                ProfileService.set_value(company, definitions[name], value, actor=person, intake=record)
            if checked.note:
                Note.create(company.pk, checked.note, person.user_id)
            Importer._finish_row(record, IMPORTED, ExtractionStatus.DONE, company_id=company.pk, duplicate=duplicate)

    @staticmethod
    def _finish_row(record, outcome: str, extraction_status: str, *, company_id=None, errors=None, duplicate=None,
                    only_if_pending: bool = False) -> None:
        """`only_if_pending`: recording a failure must never overwrite what another run already did with the row."""
        rows = IntakeRecord.objects.filter(pk=record.pk)
        if only_if_pending:
            rows = rows.filter(extraction_status=ExtractionStatus.PENDING)
        rows.update(
            company_id=company_id, extraction_status=extraction_status, updated_at=timezone.now(),
            extracted={"rowNumber": Importer._row_number(record), "outcome": outcome, "errors": errors or [], "duplicate": duplicate},
        )

    @staticmethod
    def _close(batch: ImportBatch) -> ImportBatch:
        outcomes = [(extracted or {}).get("outcome") for extracted in
                    batch.records.exclude(extraction_status=ExtractionStatus.PENDING).values_list("extracted", flat=True)]
        batch.imported_count = outcomes.count(IMPORTED)
        batch.failed_count = outcomes.count(FAILED)
        batch.skipped_count = len(outcomes) - batch.imported_count - batch.failed_count
        if not batch.records.filter(extraction_status=ExtractionStatus.PENDING).exists():
            batch.status = BatchStatus.PROCESSED
        batch.save()
        return batch
