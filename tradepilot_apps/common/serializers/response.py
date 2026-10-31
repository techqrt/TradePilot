from rest_framework import serializers


class EnvelopeSerializer(serializers.Serializer):
    """The `{status, message, data}` envelope. Subclasses declare `data`."""

    status = serializers.BooleanField()
    message = serializers.CharField()


class PageSerializer(serializers.Serializer):
    """The paging fields every list response carries next to its `data` rows."""

    presentPage = serializers.IntegerField()
    totalPage = serializers.IntegerField()
    totalCount = serializers.IntegerField()
    nextPageUrl = serializers.CharField(required=False)
    previousPageUrl = serializers.CharField(required=False)
