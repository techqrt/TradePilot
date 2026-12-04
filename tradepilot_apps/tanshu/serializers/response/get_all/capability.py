from tradepilot_apps.common.serializers.response import EnvelopeSerializer, PageSerializer
from tradepilot_apps.tanshu.serializers.response.get.capability import CapabilitySerializer


class CapabilityPageSerializer(PageSerializer):
    data = CapabilitySerializer(many=True)


class CapabilityListResponseSerializer(EnvelopeSerializer):
    data = CapabilityPageSerializer()
