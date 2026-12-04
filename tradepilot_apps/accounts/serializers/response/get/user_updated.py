from rest_framework import serializers

from tradepilot_apps.accounts.serializers.response.get.user import EnvelopeSerializer, UserSerializer


class UpdatedUserSerializer(UserSerializer):
    ownedCompanies = serializers.IntegerField(help_text="Active companies this person is the sales owner of")
    openFollowUps = serializers.IntegerField(help_text="Open or in-progress follow-ups assigned to this person")


class UserUpdatedResponseSerializer(EnvelopeSerializer):
    data = UpdatedUserSerializer()
