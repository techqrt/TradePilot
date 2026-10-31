from rest_framework import serializers

from tradepilot_apps.common.serializers.response import EnvelopeSerializer


class NoteSerializer(serializers.Serializer):
    """A note as the API returns it. Every field is optional because callers may select columns with `values`.
    `evidenceClaimIds` is returned by get, create and update (not by the list, which has `evidenceClaimCount`)."""

    noteId = serializers.IntegerField(required=False)
    companyId = serializers.IntegerField(required=False)
    companyName = serializers.CharField(required=False)
    contactId = serializers.IntegerField(required=False, allow_null=True)
    contactName = serializers.CharField(required=False, allow_null=True)
    actionId = serializers.IntegerField(required=False, allow_null=True)
    aboutClaimId = serializers.IntegerField(required=False, allow_null=True)
    parentNoteId = serializers.IntegerField(required=False, allow_null=True)
    noteType = serializers.CharField(required=False)
    content = serializers.CharField(required=False)
    verificationStatus = serializers.CharField(required=False)
    createdById = serializers.IntegerField(required=False)
    createdByName = serializers.CharField(required=False)
    replyCount = serializers.IntegerField(required=False)
    evidenceClaimCount = serializers.IntegerField(required=False)
    evidenceClaimIds = serializers.ListField(child=serializers.IntegerField(), required=False)
    createdAt = serializers.DateTimeField(required=False)
    updatedAt = serializers.DateTimeField(required=False)


class NoteResponseSerializer(EnvelopeSerializer):
    data = NoteSerializer()
