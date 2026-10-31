from rest_framework import serializers

from tradepilot_apps.common.serializers.response import EnvelopeSerializer
from tradepilot_apps.notes_actions.services.engagement import FIELD_KEYS


class EngagementValueSerializer(serializers.Serializer):
    """One derived value. `fieldKey` is the dictionary key, shown once that dictionary row is APPROVED (null before). The
    ids say which actions and notes it was worked out from."""

    fieldKey = serializers.CharField(allow_null=True)
    value = serializers.JSONField(allow_null=True)
    sourceActionIds = serializers.ListField(child=serializers.IntegerField())
    sourceNoteIds = serializers.ListField(child=serializers.IntegerField())


EngagementFieldsSerializer = type(
    "EngagementFieldsSerializer", (serializers.Serializer,), {name: EngagementValueSerializer() for name in FIELD_KEYS}
)


class EngagementSerializer(serializers.Serializer):
    companyId = serializers.IntegerField()
    companyName = serializers.CharField()
    fields = EngagementFieldsSerializer()


class EngagementResponseSerializer(EnvelopeSerializer):
    data = EngagementSerializer()
