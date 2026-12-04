from tradepilot_apps.accounts.serializers.response.get.user import EnvelopeSerializer, UserSerializer
from tradepilot_apps.common.serializers.response import PageSerializer


class UserPageSerializer(PageSerializer):
    data = UserSerializer(many=True)


class UserListResponseSerializer(EnvelopeSerializer):
    data = UserPageSerializer()
