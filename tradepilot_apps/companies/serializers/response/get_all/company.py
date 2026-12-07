from rest_framework import serializers

from tradepilot_apps.common.serializers.response import EnvelopeSerializer, PageSerializer
from tradepilot_apps.companies.serializers.response.get.company import CompanySerializer


class CompanyListItemSerializer(CompanySerializer):
    """A company in the list: the company plus two worked-out values. `currentScore` is null when it was never scored."""

    contactCount = serializers.IntegerField(required=False)
    currentScore = serializers.IntegerField(required=False, allow_null=True)


class CompanyPageSerializer(PageSerializer):
    data = CompanyListItemSerializer(many=True)


class CompanyListResponseSerializer(EnvelopeSerializer):
    data = CompanyPageSerializer()
