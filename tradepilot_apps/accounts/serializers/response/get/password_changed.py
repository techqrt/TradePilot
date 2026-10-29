from tradepilot_apps.accounts.serializers.response.get.login import TokenPairSerializer
from tradepilot_apps.accounts.serializers.response.get.user import EnvelopeSerializer


class PasswordChangedResponseSerializer(EnvelopeSerializer):
    data = TokenPairSerializer()
