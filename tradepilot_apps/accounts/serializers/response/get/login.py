from rest_framework import serializers

from tradepilot_apps.accounts.serializers.response.get.user import EnvelopeSerializer, UserSerializer


class TokenPairSerializer(serializers.Serializer):
    tokenType = serializers.CharField()
    accessToken = serializers.CharField()
    refreshToken = serializers.CharField()
    expiresIn = serializers.IntegerField(help_text="Seconds until the access token expires")


class LoginDataSerializer(TokenPairSerializer):
    user = UserSerializer()


class LoginResponseSerializer(EnvelopeSerializer):
    data = LoginDataSerializer()
