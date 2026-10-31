from tradepilot_apps.common.serializers.response import EnvelopeSerializer, PageSerializer
from tradepilot_apps.evidence.serializers.response.get.conflict import ConflictSerializer


class ConflictPageSerializer(PageSerializer):
    data = ConflictSerializer(many=True)


class ConflictListResponseSerializer(EnvelopeSerializer):
    data = ConflictPageSerializer()
