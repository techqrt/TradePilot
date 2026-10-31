from tradepilot_apps.common.serializers.response import EnvelopeSerializer, PageSerializer
from tradepilot_apps.dictionary.serializers.response.get.field import FieldSerializer


class FieldPageSerializer(PageSerializer):
    data = FieldSerializer(many=True)


class FieldListResponseSerializer(EnvelopeSerializer):
    data = FieldPageSerializer()
