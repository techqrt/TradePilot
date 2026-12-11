from rest_framework import serializers

from tradepilot_apps.common.serializers.response import EnvelopeSerializer


class ActionSerializer(serializers.Serializer):
    """An action as the API returns it. Every field is optional because callers may select columns with `values`.
    `isOverdue` is computed (open or in progress and past its due time); it is never stored."""

    actionId = serializers.IntegerField(required=False)
    companyId = serializers.IntegerField(required=False)
    companyName = serializers.CharField(required=False)
    contactId = serializers.IntegerField(required=False, allow_null=True)
    contactName = serializers.CharField(required=False, allow_null=True)
    actionType = serializers.CharField(required=False)
    channel = serializers.CharField(required=False, allow_null=True)
    title = serializers.CharField(required=False)
    subject = serializers.CharField(required=False, allow_null=True)
    message = serializers.CharField(required=False, allow_null=True)
    status = serializers.CharField(required=False)
    priority = serializers.CharField(required=False)
    dueAt = serializers.DateTimeField(required=False, allow_null=True)
    assignedToId = serializers.IntegerField(required=False, allow_null=True)
    assignedToName = serializers.CharField(required=False, allow_null=True)
    outcome = serializers.CharField(required=False, allow_null=True)
    responseSentiment = serializers.CharField(required=False, allow_null=True)
    outcomeNote = serializers.CharField(required=False, allow_null=True)
    quotationValue = serializers.DecimalField(max_digits=14, decimal_places=2, required=False, allow_null=True)
    quotationCurrency = serializers.CharField(required=False, allow_null=True)
    completedAt = serializers.DateTimeField(required=False, allow_null=True)
    closedById = serializers.IntegerField(required=False, allow_null=True, help_text="Who finished or cancelled it; null while open and for actions closed before this was recorded")
    closedByName = serializers.CharField(required=False, allow_null=True)
    sentAt = serializers.DateTimeField(required=False, allow_null=True, help_text="When TradePilot emailed it (`action/send`); null when it was never sent from here")
    origin = serializers.CharField(required=False)
    sourceSuggestionId = serializers.IntegerField(required=False, allow_null=True)
    createdById = serializers.IntegerField(required=False)
    createdByName = serializers.CharField(required=False)
    isOverdue = serializers.BooleanField(required=False)
    createdAt = serializers.DateTimeField(required=False)
    updatedAt = serializers.DateTimeField(required=False)


class ActionResponseSerializer(EnvelopeSerializer):
    data = ActionSerializer()
