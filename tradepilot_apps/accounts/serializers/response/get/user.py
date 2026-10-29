from rest_framework import serializers


class UserSerializer(serializers.Serializer):
    """The user as the API returns it. Every field is optional because callers may select columns with `values`."""

    userId = serializers.IntegerField(required=False)
    email = serializers.EmailField(required=False)
    name = serializers.CharField(required=False)
    role = serializers.CharField(required=False)
    isActive = serializers.BooleanField(required=False)
    lastLogin = serializers.DateTimeField(required=False, allow_null=True)
    createdAt = serializers.DateTimeField(required=False)
    updatedAt = serializers.DateTimeField(required=False)


class EnvelopeSerializer(serializers.Serializer):
    status = serializers.BooleanField()
    message = serializers.CharField()
