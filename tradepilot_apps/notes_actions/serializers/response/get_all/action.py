from tradepilot_apps.common.serializers.response import EnvelopeSerializer, PageSerializer
from tradepilot_apps.notes_actions.serializers.response.get.action import ActionSerializer


class ActionPageSerializer(PageSerializer):
    data = ActionSerializer(many=True)


class ActionListResponseSerializer(EnvelopeSerializer):
    data = ActionPageSerializer()
