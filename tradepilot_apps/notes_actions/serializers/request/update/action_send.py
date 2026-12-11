from rest_framework import serializers

from tradepilot_apps.common.serializers.fields import AwareDateTimeField
from tradepilot_apps.notes_actions.dataclasses.request.update.action_send import SendAction


class SendActionSerializer(serializers.Serializer):
    action_id = serializers.IntegerField(min_value=1)
    expected_updated_at = AwareDateTimeField(required=False)

    def create(self, validated_data: dict) -> SendAction:
        return SendAction(**validated_data)
