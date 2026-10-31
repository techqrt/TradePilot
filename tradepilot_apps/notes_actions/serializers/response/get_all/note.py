from tradepilot_apps.common.serializers.response import EnvelopeSerializer, PageSerializer
from tradepilot_apps.notes_actions.serializers.response.get.note import NoteSerializer


class NotePageSerializer(PageSerializer):
    data = NoteSerializer(many=True)


class NoteListResponseSerializer(EnvelopeSerializer):
    data = NotePageSerializer()
