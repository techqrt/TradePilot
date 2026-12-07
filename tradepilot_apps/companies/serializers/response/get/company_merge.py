from rest_framework import serializers

from tradepilot_apps.common.serializers.response import EnvelopeSerializer


class CompanyMergeSerializer(serializers.Serializer):
    """What a merge moves (preview) or moved (merge). Counts are of active rows."""

    survivorId = serializers.IntegerField()
    survivorName = serializers.CharField()
    duplicateId = serializers.IntegerField()
    duplicateName = serializers.CharField()
    contactsMoving = serializers.IntegerField()
    contactsStayingBehind = serializers.IntegerField()
    doNotContactCarried = serializers.IntegerField()
    notesMoving = serializers.IntegerField()
    notesStayingBehind = serializers.IntegerField()
    followUpsMoving = serializers.IntegerField()
    nameBecomesAlias = serializers.BooleanField()
    blockers = serializers.ListField(child=serializers.CharField())


class CompanyMergeResponseSerializer(EnvelopeSerializer):
    data = CompanyMergeSerializer()
