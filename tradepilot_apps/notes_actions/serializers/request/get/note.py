from rest_framework import serializers

from tradepilot_apps.common.models import VerificationStatus
from tradepilot_apps.common.serializers.fields import OptionalIntegerField, StrictChoiceField
from tradepilot_apps.common.serializers.request.get import GetSerializer
from tradepilot_apps.common.serializers.request.get_all import FilteredGetAllSerializer
from tradepilot_apps.notes_actions.dataclasses.request.get.note import GetAllNotes, GetNote
from tradepilot_apps.notes_actions.models.note import NoteType


class GetNoteSerializer(GetSerializer):
    note_id = serializers.IntegerField(min_value=1)

    def create(self, validated_data: dict) -> GetNote:
        return GetNote(**validated_data)


class GetAllNotesSerializer(FilteredGetAllSerializer):
    """Filters are all optional; a blank one means not sent. `top_level_only` leaves out replies, `parent_note_id` lists one thread."""

    dataclass_type = GetAllNotes
    filter_names = ("company_id", "note_type", "verification_status", "contact_id", "action_id", "about_claim_id",
                    "parent_note_id", "created_by_id")

    company_id = OptionalIntegerField(min_value=1)
    note_type = StrictChoiceField(choices=NoteType.choices, required=False, allow_blank=True, default=None)
    verification_status = StrictChoiceField(choices=VerificationStatus.choices, required=False, allow_blank=True, default=None)
    contact_id = OptionalIntegerField(min_value=1)
    action_id = OptionalIntegerField(min_value=1)
    about_claim_id = OptionalIntegerField(min_value=1)
    parent_note_id = OptionalIntegerField(min_value=1)
    created_by_id = OptionalIntegerField(min_value=1)
    top_level_only = serializers.BooleanField(required=False, default=False)
