from tradepilot_apps.common.serializers.response import EnvelopeSerializer, PageSerializer
from tradepilot_apps.research.serializers.response.get.criteria import CriteriaSerializer


class CriteriaPageSerializer(PageSerializer):
    data = CriteriaSerializer(many=True)


class CriteriaListResponseSerializer(EnvelopeSerializer):
    data = CriteriaPageSerializer()
