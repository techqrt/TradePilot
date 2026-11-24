from tradepilot_apps.common.serializers.response import EnvelopeSerializer, PageSerializer
from tradepilot_apps.research.serializers.response.get.run import RunSerializer


class RunPageSerializer(PageSerializer):
    data = RunSerializer(many=True)


class RunListResponseSerializer(EnvelopeSerializer):
    data = RunPageSerializer()
