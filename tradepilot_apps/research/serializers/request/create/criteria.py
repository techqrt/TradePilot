from rest_framework import serializers

from tradepilot_apps.common.serializers.fields import StrictCharField, StrictChoiceField
from tradepilot_apps.research.dataclasses.request.create.criteria import CreateCriteria
from tradepilot_apps.research.models import EvidenceThreshold, Recency, ResearchDepth


class CriteriaFieldsSerializer(serializers.Serializer):
    """What a saved criteria set holds. The question and source keys come from `research/criteria/options/get/`."""

    depth = StrictChoiceField(choices=ResearchDepth.choices, required=False)
    evidence_threshold = StrictChoiceField(choices=EvidenceThreshold.choices, required=False)
    recency = StrictChoiceField(choices=Recency.choices, required=False)


class CreateCriteriaSerializer(CriteriaFieldsSerializer):
    name = StrictCharField(max_length=150)
    questions = serializers.ListField(child=serializers.CharField(max_length=50), max_length=50)
    sources = serializers.ListField(child=serializers.CharField(max_length=50), max_length=20)

    def create(self, validated_data: dict) -> CreateCriteria:
        fields = dict(validated_data)
        return CreateCriteria(name=fields.pop("name"), questions=fields.pop("questions"), sources=fields.pop("sources"), optional_fields=fields)
