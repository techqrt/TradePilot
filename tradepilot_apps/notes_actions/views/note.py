import logging

from rest_framework import status
from rest_framework.response import Response

from tradepilot_apps.accounts.models import User
from tradepilot_apps.common.common import Common
from tradepilot_apps.common.exceptions import NotFoundError
from tradepilot_apps.common.pagination import page_of
from tradepilot_apps.common.serializers.response import EnvelopeSerializer
from tradepilot_apps.common.utils import Utils
from tradepilot_apps.companies.models import Company
from tradepilot_apps.notes_actions.dataclasses.request.create.note import CreateNote
from tradepilot_apps.notes_actions.dataclasses.request.delete.note import DeleteNote
from tradepilot_apps.notes_actions.dataclasses.request.get.note import GetAllNotes, GetNote
from tradepilot_apps.notes_actions.dataclasses.request.update.note import UpdateNote
from tradepilot_apps.notes_actions.models import Note
from tradepilot_apps.notes_actions.serializers.response.get.note import NoteResponseSerializer
from tradepilot_apps.notes_actions.serializers.response.get_all.note import NoteListResponseSerializer
from tradepilot_apps.notes_actions.utils import NoteUtils

logger = logging.getLogger(__name__)

CLAIM_IDS = "evidenceClaimIds"


class NoteView:
    """A note is an internal record and its body is personal data: this class logs ids only. Writing a note never
    creates or changes an evidence claim; it can only link claims. Only the author changes or deletes a note."""

    def __init__(self) -> None:
        self.data_create = "Note created"
        self.data_update = "Note updated"
        self.data_delete = "Note deleted"
        self.data_get = "Note fetched"
        self.data_get_all = "Notes fetched"
        self.data_no_match = "Note not found"

    @Common(response_handler=NoteResponseSerializer).exception_handler
    def create_extract(self, params: CreateNote) -> Response:
        Company.get_active(params.company_id)
        note = Note.create(
            params.company_id, params.content, params.user_id, params.note_type or "GENERAL",
            evidence_claim_ids=params.evidence_claim_ids, verification_status=params.verification_status, **params.related,
        )
        logger.info("Note created: note_id=%s company_id=%s by user_id=%s", note.note_id, params.company_id, params.user_id)
        return Response(
            status=status.HTTP_201_CREATED, data=Utils.success_response_data(message=self.data_create, data=self._row(note.note_id))
        )

    @Common(response_handler=NoteResponseSerializer).exception_handler
    def update_extract(self, params: UpdateNote) -> Response:
        Note.update(params.note_id, params.fields, User.get_active(params.user_id), evidence_claim_ids=params.evidence_claim_ids,
                    expected_updated_at=params.expected_updated_at)
        changed = sorted(params.fields) + ([CLAIM_IDS] if params.evidence_claim_ids is not None else [])
        logger.info("Note updated: note_id=%s fields=%s by user_id=%s", params.note_id, changed, params.user_id)
        return Response(
            status=status.HTTP_200_OK, data=Utils.success_response_data(message=self.data_update, data=self._row(params.note_id))
        )

    @Common(response_handler=EnvelopeSerializer).exception_handler
    def delete_extract(self, params: DeleteNote) -> Response:
        Note.remove(params.note_id, User.get_active(params.user_id))
        logger.info("Note deactivated: note_id=%s by user_id=%s", params.note_id, params.user_id)
        return Response(status=status.HTTP_200_OK, data=Utils.success_response_data(message=self.data_delete))

    @Common(response_handler=NoteResponseSerializer).exception_handler
    def get_extract(self, params: GetNote) -> Response:
        wanted = params.values_list
        columns = [name for name in wanted if name != CLAIM_IDS]
        mapper = NoteUtils(columns_required=columns)
        row = Note.get(params.note_id, mapper.db_columns if columns or not wanted else ["note_id"])
        if row is None:
            raise NotFoundError(self.data_no_match)
        data = mapper.mapper([row])[0] if columns or not wanted else {}
        if not wanted or CLAIM_IDS in wanted:
            data[CLAIM_IDS] = Note.claim_ids(params.note_id)
        return Response(status=status.HTTP_200_OK, data=Utils.success_response_data(message=self.data_get, data=data))

    @Common(response_handler=NoteListResponseSerializer).exception_handler
    def get_all_extract(self, params: GetAllNotes) -> Response:
        if params.company_id is not None and Company.get(params.company_id, ["company_id"]) is None:
            raise NotFoundError("Company not found")
        mapper = NoteUtils(columns_required=params.values_list)
        rows = Note.get_all(
            values=mapper.db_columns,
            ordering=mapper.ordering_for(params.sort_by, params.is_descending),
            filter_key=mapper.filter_column_for(params.filter_key),
            filter_value=params.filter_value,
            search_key=params.search_key,
            from_date=params.from_date,
            to_date=params.to_date,
            named_filters=params.named_filters,
            top_level_only=params.top_level_only,
        )
        return Response(
            status=status.HTTP_200_OK,
            data=Utils.success_response_data(message=self.data_get_all, data=page_of(rows, mapper, params)),
        )

    @staticmethod
    def _row(note_id: int) -> dict:
        mapper = NoteUtils()
        data = mapper.mapper([Note.get(note_id, mapper.db_columns)])[0]
        data[CLAIM_IDS] = Note.claim_ids(note_id)
        return data
