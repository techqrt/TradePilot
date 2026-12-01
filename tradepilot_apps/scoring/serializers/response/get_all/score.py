from tradepilot_apps.common.serializers.response import EnvelopeSerializer, PageSerializer
from tradepilot_apps.scoring.serializers.response.get.score import ScoreSerializer


class ScorePageSerializer(PageSerializer):
    data = ScoreSerializer(many=True)


class ScoreListResponseSerializer(EnvelopeSerializer):
    data = ScorePageSerializer()
