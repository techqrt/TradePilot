from rest_framework import serializers

from tradepilot.constants import Constants
from tradepilot_apps.common.serializers.fields import AwareDateTimeField
from tradepilot_apps.notes_actions.dataclasses.request.update.note import UpdateNote
from tradepilot_apps.notes_actions.serializers.request.create.note import CONTENT_MAX_LENGTH, NoteFieldsSerializer


class UpdateNoteSerializer(NoteFieldsSerializer):
    """Send only what changes. A link (contact, action, claim) set to null is removed; the body, type and status cannot be
    cleared. `evidence_claim_ids` replaces the whole set of linked claims. Only the author may update a note."""

    note_id = serializers.IntegerField(min_value=1)
    expected_updated_at = AwareDateTimeField(required=False)
    content = serializers.CharField(max_length=CONTENT_MAX_LENGTH, required=False)

    def validate(self, attrs: dict) -> dict:
        if set(attrs) - {"expected_updated_at"} == {"note_id"}:
            raise serializers.ValidationError({"non_field_errors": [Constants.nothing_to_update]})
        return attrs

    def create(self, validated_data: dict) -> UpdateNote:
        fields = dict(validated_data)
        note_id = fields.pop("note_id")
        claim_ids = fields.pop("evidence_claim_ids", None)
        expected = fields.pop("expected_updated_at", None)
        return UpdateNote(note_id=note_id, fields=fields, evidence_claim_ids=claim_ids, expected_updated_at=expected)
