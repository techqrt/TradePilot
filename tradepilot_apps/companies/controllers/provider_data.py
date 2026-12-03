from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

from tradepilot_apps.common.serializer_validations import SerializerValidations
from tradepilot_apps.common.swagger import SwaggerPage
from tradepilot_apps.companies.serializers.request.get.provider_data import GetProviderDataSerializer
from tradepilot_apps.companies.serializers.response.get.provider_data import ProviderDataResponseSerializer
from tradepilot_apps.companies.views.provider_data import ProviderDataView


class ProviderDataViewController:
    @staticmethod
    @extend_schema(
        summary="Read stored provider data",
        description="What a data provider (Apollo) returned about the company, exactly as received. It holds company data and job "
        "postings; Apollo's records about individual people are not stored.",
        parameters=[OpenApiParameter(name="company_id", description="Company id", required=True, type=OpenApiTypes.INT,
                                     location=OpenApiParameter.QUERY)],
        responses=SwaggerPage.response(description="The stored records", response=ProviderDataResponseSerializer),
    )
    @api_view(["GET"])
    @permission_classes([IsAuthenticated])
    @SerializerValidations(serializer=GetProviderDataSerializer).validate
    def get(request: Request) -> Response:
        return ProviderDataView().get_extract(params=request.params)
