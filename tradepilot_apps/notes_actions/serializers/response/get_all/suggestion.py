from tradepilot_apps.common.serializers.response import EnvelopeSerializer, PageSerializer
from tradepilot_apps.notes_actions.serializers.response.get.suggestion import SuggestionSerializer


class SuggestionPageSerializer(PageSerializer):
    data = SuggestionSerializer(many=True)


class SuggestionListResponseSerializer(EnvelopeSerializer):
    data = SuggestionPageSerializer()
