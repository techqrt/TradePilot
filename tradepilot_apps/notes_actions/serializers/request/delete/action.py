from rest_framework import serializers

from tradepilot_apps.notes_actions.dataclasses.request.delete.action import DeleteAction


class DeleteActionSerializer(serializers.Serializer):
    action_id = serializers.IntegerField(min_value=1)

    def create(self, validated_data: dict) -> DeleteAction:
        return DeleteAction(**validated_data)
