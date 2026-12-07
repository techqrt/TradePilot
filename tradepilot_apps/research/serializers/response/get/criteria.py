from rest_framework import serializers

from tradepilot_apps.common.serializers.response import EnvelopeSerializer


class CriteriaSerializer(serializers.Serializer):
    """A saved research criteria set. Every field is optional because callers may select columns with `values`."""

    criteriaId = serializers.IntegerField(required=False)
    name = serializers.CharField(required=False)
    questions = serializers.ListField(child=serializers.CharField(), required=False)
    depth = serializers.CharField(required=False)
    evidenceThreshold = serializers.CharField(required=False)
    recency = serializers.CharField(required=False)
    sources = serializers.ListField(child=serializers.CharField(), required=False)
    createdById = serializers.IntegerField(required=False)
    createdByName = serializers.CharField(required=False)
    createdAt = serializers.DateTimeField(required=False)
    updatedAt = serializers.DateTimeField(required=False)


class CriteriaResponseSerializer(EnvelopeSerializer):
    data = CriteriaSerializer()


class OptionSerializer(serializers.Serializer):
    value = serializers.CharField()
    label = serializers.CharField()


class DepthOptionSerializer(OptionSerializer):
    searchBudget = serializers.IntegerField(help_text="Calls a run may make at this depth, from the server's setting")


class ThresholdOptionSerializer(OptionSerializer):
    enforced = serializers.BooleanField(help_text="false: the choice is recorded but a run does not apply it yet")


class RecencyOptionSerializer(OptionSerializer):
    days = serializers.IntegerField()


class SourceOptionSerializer(serializers.Serializer):
    sourceKey = serializers.CharField()
    name = serializers.CharField()
    state = serializers.CharField()


class CriteriaOptionsSerializer(serializers.Serializer):
    questions = OptionSerializer(many=True)
    depths = DepthOptionSerializer(many=True)
    evidenceThresholds = ThresholdOptionSerializer(many=True)
    recencies = RecencyOptionSerializer(many=True)
    sources = SourceOptionSerializer(many=True)


class CriteriaOptionsResponseSerializer(EnvelopeSerializer):
    data = CriteriaOptionsSerializer()
