from rest_framework import serializers

from tradepilot_apps.common.serializers.response import EnvelopeSerializer, PageSerializer


class TimelineItemSerializer(serializers.Serializer):
    """One event in the history. `kind` says which of the three it is; the fields of the other kinds are null."""

    kind = serializers.CharField()
    id = serializers.IntegerField()
    occurredAt = serializers.DateTimeField()
    updatedAt = serializers.DateTimeField()
    title = serializers.CharField()
    companyId = serializers.IntegerField()
    contactId = serializers.IntegerField(allow_null=True)
    contactName = serializers.CharField(allow_null=True)
    actorId = serializers.IntegerField(allow_null=True)
    actorName = serializers.CharField(allow_null=True)
    # notes
    noteType = serializers.CharField(allow_null=True)
    content = serializers.CharField(allow_null=True)
    verificationStatus = serializers.CharField(allow_null=True)
    parentNoteId = serializers.IntegerField(allow_null=True)
    replyCount = serializers.IntegerField(allow_null=True)
    # actions
    actionType = serializers.CharField(allow_null=True)
    channel = serializers.CharField(allow_null=True)
    status = serializers.CharField(allow_null=True)
    priority = serializers.CharField(allow_null=True)
    outcome = serializers.CharField(allow_null=True)
    dueAt = serializers.DateTimeField(allow_null=True)
    isOverdue = serializers.BooleanField(allow_null=True)
    assignedToName = serializers.CharField(allow_null=True)
    closedByName = serializers.CharField(allow_null=True, help_text="Who finished or cancelled the action; null otherwise")
    # suggestion decisions
    suggestionType = serializers.CharField(allow_null=True)
    state = serializers.CharField(allow_null=True)
    decisionReason = serializers.CharField(allow_null=True)
    acceptedActionId = serializers.IntegerField(allow_null=True)


class TimelinePageSerializer(PageSerializer):
    data = TimelineItemSerializer(many=True)


class TimelineListResponseSerializer(EnvelopeSerializer):
    data = TimelinePageSerializer()
