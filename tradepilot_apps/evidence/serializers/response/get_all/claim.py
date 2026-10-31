from tradepilot_apps.common.serializers.response import EnvelopeSerializer, PageSerializer
from tradepilot_apps.evidence.serializers.response.get.claim import ClaimSerializer


class ClaimPageSerializer(PageSerializer):
    data = ClaimSerializer(many=True)


class ClaimListResponseSerializer(EnvelopeSerializer):
    data = ClaimPageSerializer()
