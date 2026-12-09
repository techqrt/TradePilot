from rest_framework import serializers

from tradepilot_apps.evidence.dataclasses.request.update.conflict_reopen import ReopenConflict


class ReopenConflictSerializer(serializers.Serializer):
    conflict_id = serializers.IntegerField(min_value=1)
    note = serializers.CharField(max_length=5000)

    def create(self, validated_data: dict) -> ReopenConflict:
        return ReopenConflict(**validated_data)
