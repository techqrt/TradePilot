from tradepilot_apps.common.serializers.response import EnvelopeSerializer, PageSerializer
from tradepilot_apps.scoring.serializers.response.get.fit import FitScoreSerializer


class FitScorePageSerializer(PageSerializer):
    data = FitScoreSerializer(many=True)


class FitScoreListResponseSerializer(EnvelopeSerializer):
    data = FitScorePageSerializer()
