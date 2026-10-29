from tradepilot_apps.accounts.serializers.response.get.user import EnvelopeSerializer, UserSerializer


class MeResponseSerializer(EnvelopeSerializer):
    data = UserSerializer()
