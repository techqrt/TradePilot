from rest_framework import serializers

from tradepilot_apps.notes_actions.dataclasses.request.delete.note import DeleteNote


class DeleteNoteSerializer(serializers.Serializer):
    note_id = serializers.IntegerField(min_value=1)

    def create(self, validated_data: dict) -> DeleteNote:
        return DeleteNote(**validated_data)
