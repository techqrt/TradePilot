from rest_framework import serializers

from tradepilot_apps.common.serializers.response import EnvelopeSerializer


class ActionStatusCountsSerializer(serializers.Serializer):
    DRAFT = serializers.IntegerField()
    OPEN = serializers.IntegerField()
    IN_PROGRESS = serializers.IntegerField()
    DONE = serializers.IntegerField()
    CANCELLED = serializers.IntegerField()


class ActionCountSerializer(serializers.Serializer):
    total = serializers.IntegerField()
    overdue = serializers.IntegerField()
    byStatus = ActionStatusCountsSerializer()


class ActionCountResponseSerializer(EnvelopeSerializer):
    data = ActionCountSerializer()
