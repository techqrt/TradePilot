from tradepilot_apps.common.serializers.response import EnvelopeSerializer, PageSerializer
from tradepilot_apps.scoring.serializers.response.get.config import ConfigSerializer


class ConfigPageSerializer(PageSerializer):
    data = ConfigSerializer(many=True)


class ConfigListResponseSerializer(EnvelopeSerializer):
    data = ConfigPageSerializer()
