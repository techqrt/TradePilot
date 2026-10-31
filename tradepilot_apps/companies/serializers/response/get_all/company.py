from tradepilot_apps.common.serializers.response import EnvelopeSerializer, PageSerializer
from tradepilot_apps.companies.serializers.response.get.company import CompanySerializer


class CompanyPageSerializer(PageSerializer):
    data = CompanySerializer(many=True)


class CompanyListResponseSerializer(EnvelopeSerializer):
    data = CompanyPageSerializer()
