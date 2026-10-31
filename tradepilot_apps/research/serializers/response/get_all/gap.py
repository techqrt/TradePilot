from tradepilot_apps.common.serializers.response import EnvelopeSerializer, PageSerializer
from tradepilot_apps.research.serializers.response.get.gap import GapSerializer


class GapPageSerializer(PageSerializer):
    data = GapSerializer(many=True)


class GapListResponseSerializer(EnvelopeSerializer):
    data = GapPageSerializer()
