from tradepilot_apps.common.serializers.response import EnvelopeSerializer
from tradepilot_apps.evidence.serializers.response.get.profile import ProfileFieldSerializer


class ProfileFieldResponseSerializer(EnvelopeSerializer):
    data = ProfileFieldSerializer()
