from rest_framework import serializers

from tradepilot_apps.common.models import VerificationStatus
from tradepilot_apps.common.serializers.fields import StrictChoiceField
from tradepilot_apps.notes_actions.dataclasses.request.create.note import CreateNote
from tradepilot_apps.notes_actions.models.note import NoteType

# What a person can say about their own note. INFERRED and UNVERIFIED belong to suggestions and research.
PERSON_STATUSES = [(status.value, status.label) for status in
                   (VerificationStatus.USER_PROVIDED, VerificationStatus.CONFLICTING, VerificationStatus.VERIFIED)]
CONTENT_MAX_LENGTH = 5000


class NoteFieldsSerializer(serializers.Serializer):
    """The columns of a note a person can set. The author, company and thread position are never taken from an update."""

    note_type = StrictChoiceField(choices=NoteType.choices, required=False)
    contact_id = serializers.IntegerField(min_value=1, required=False, allow_null=True)
    action_id = serializers.IntegerField(min_value=1, required=False, allow_null=True)
    about_claim_id = serializers.IntegerField(min_value=1, required=False, allow_null=True)
    evidence_claim_ids = serializers.ListField(child=serializers.IntegerField(min_value=1), required=False, max_length=50)
    verification_status = StrictChoiceField(choices=PERSON_STATUSES, required=False)


class CreateNoteSerializer(NoteFieldsSerializer):
    company_id = serializers.IntegerField(min_value=1)
    content = serializers.CharField(max_length=CONTENT_MAX_LENGTH)
    parent_note_id = serializers.IntegerField(min_value=1, required=False, allow_null=True)

    def create(self, validated_data: dict) -> CreateNote:
        return CreateNote(**validated_data)
