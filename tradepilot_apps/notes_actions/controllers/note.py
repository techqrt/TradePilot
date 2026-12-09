from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

from tradepilot_apps.common.models import VerificationStatus
from tradepilot_apps.common.serializer_validations import SerializerValidations
from tradepilot_apps.common.serializers.response import EnvelopeSerializer
from tradepilot_apps.common.swagger import SwaggerPage
from tradepilot_apps.notes_actions.models.note import NoteType
from tradepilot_apps.notes_actions.serializers.request.create.note import CreateNoteSerializer
from tradepilot_apps.notes_actions.serializers.request.delete.note import DeleteNoteSerializer
from tradepilot_apps.notes_actions.serializers.request.get.note import GetAllNotesSerializer, GetNoteSerializer
from tradepilot_apps.notes_actions.serializers.request.update.note import UpdateNoteSerializer
from tradepilot_apps.notes_actions.serializers.response.get.note import NoteResponseSerializer
from tradepilot_apps.notes_actions.serializers.response.get_all.note import NoteListResponseSerializer
from tradepilot_apps.notes_actions.views.note import NoteView


def _int(name: str, description: str, required: bool = False) -> OpenApiParameter:
    return OpenApiParameter(name=name, description=description, required=required, type=OpenApiTypes.INT, location=OpenApiParameter.QUERY)


class NoteViewController:
    @staticmethod
    @extend_schema(
        summary="Create a note or reply",
        description="Write a note about an active company: an internal record, kept apart from public research and "
        "never turned into an evidence claim. Optionally tie it to a contact or an action of the same company, comment "
        "on one claim (`about_claim_id`), reply to a top-level note (`parent_note_id`; replies go one level deep) and "
        "link the claims it relies on (`evidence_claim_ids`; only linked, never changed). Status is USER_PROVIDED "
        "unless you say CONFLICTING (it contradicts a known claim) or VERIFIED, which is refused unless a VERIFIED "
        "claim is linked. The author is the signed-in user. The body is personal data and is never logged.",
        request=CreateNoteSerializer,
        responses=SwaggerPage.response(description="The created note", success=201, response=NoteResponseSerializer),
    )
    @api_view(["POST"])
    @permission_classes([IsAuthenticated])
    @SerializerValidations(serializer=CreateNoteSerializer).validate
    def create(request: Request) -> Response:
        return NoteView().create_extract(params=request.params)

    @staticmethod
    @extend_schema(
        summary="Update a note (author only)",
        description=("Change a note. Only its author (403 for anyone else, admins included). Send only what changes: a "
            "contact, action or claim link set to null is removed; the body, type and status cannot be cleared. "
            "`evidence_claim_ids` replaces the linked claims. A note cannot move to another company or thread. VERIFIED "
            "needs a linked VERIFIED claim, also after unlinking."
            " Optional `expected_updated_at` (the `updatedAt` you read, sent back unchanged): 409 and nothing saved if the record changed since."),
        request=UpdateNoteSerializer,
        responses=SwaggerPage.response(description="The updated note", response=NoteResponseSerializer),
    )
    @api_view(["PUT"])
    @permission_classes([IsAuthenticated])
    @SerializerValidations(serializer=UpdateNoteSerializer).validate
    def update(request: Request) -> Response:
        return NoteView().update_extract(params=request.params)

    @staticmethod
    @extend_schema(
        summary="Delete a note (author only)",
        description="Deactivate a note (soft delete; the row stays for audit). Only its author (403 otherwise). A note "
        "that still has replies cannot be deleted (409): their authors remove them first.",
        parameters=[_int("note_id", "Note id", required=True)],
        responses=SwaggerPage.response(description="Note deactivated", response=EnvelopeSerializer),
    )
    @api_view(["DELETE"])
    @permission_classes([IsAuthenticated])
    @SerializerValidations(serializer=DeleteNoteSerializer).validate
    def delete(request: Request) -> Response:
        return NoteView().delete_extract(params=request.params)

    @staticmethod
    @extend_schema(
        summary="Get one note",
        description="Get one note, with the ids of the claims it links (`evidenceClaimIds`). Use `values` to pick fields.",
        parameters=[_int("note_id", "Note id", required=True), *SwaggerPage.get_parameters()],
        responses=SwaggerPage.response(description="The note", response=NoteResponseSerializer),
    )
    @api_view(["GET"])
    @permission_classes([IsAuthenticated])
    @SerializerValidations(serializer=GetNoteSerializer).validate
    def get(request: Request) -> Response:
        return NoteView().get_extract(params=request.params)

    @staticmethod
    @extend_schema(
        summary="List notes",
        description="List notes, newest first, a page at a time. Conflicting notes are never hidden: filter on "
        "`verification_status` to find them. `top_level_only=true` leaves out replies; `parent_note_id` lists one "
        "thread. Every row has `replyCount` and `evidenceClaimCount`. `search_key` looks in the body. Notes of a "
        "deactivated company are never returned (404 when company_id points at one). Sort with response field names "
        "(noteId, createdAt, updatedAt, noteType, verificationStatus); filter_key: noteType, verificationStatus, "
        "companyId, contactId, actionId, aboutClaimId, parentNoteId, createdById.",
        parameters=[
            *SwaggerPage.get_all_parameters(filter_keys=["noteType", "verificationStatus", "companyId", "contactId",
                                                         "actionId", "aboutClaimId", "parentNoteId", "createdById"]),
            _int("company_id", "Only notes of this company"), _int("contact_id", "Only notes about this contact"),
            _int("action_id", "Only notes tied to this action"), _int("about_claim_id", "Only notes about this claim"),
            _int("parent_note_id", "Only the replies to this note"), _int("created_by_id", "Only notes written by this user"),
            OpenApiParameter(name="note_type", required=False, type=OpenApiTypes.STR, location=OpenApiParameter.QUERY,
                             enum=[kind.value for kind in NoteType]),
            OpenApiParameter(name="verification_status", required=False, type=OpenApiTypes.STR, location=OpenApiParameter.QUERY,
                             enum=[status.value for status in VerificationStatus]),
            OpenApiParameter(name="top_level_only", required=False, type=OpenApiTypes.BOOL, location=OpenApiParameter.QUERY, default=False),
        ],
        responses=SwaggerPage.response(description="A page of notes", response=NoteListResponseSerializer),
    )
    @api_view(["GET"])
    @permission_classes([IsAuthenticated])
    @SerializerValidations(serializer=GetAllNotesSerializer).validate
    def get_all(request: Request) -> Response:
        return NoteView().get_all_extract(params=request.params)
