from rest_framework import serializers

from tradepilot_apps.common.serializers.response import EnvelopeSerializer


class CompanyDeletedSerializer(serializers.Serializer):
    """What the delete took out of every list. It is all kept, and comes back on restore."""

    hiddenContacts = serializers.IntegerField()
    hiddenDoNotContact = serializers.IntegerField()
    hiddenFollowUps = serializers.IntegerField()


class CompanyDeletedResponseSerializer(EnvelopeSerializer):
    data = CompanyDeletedSerializer()
