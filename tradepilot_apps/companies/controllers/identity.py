from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

from tradepilot_apps.common.serializer_validations import SerializerValidations
from tradepilot_apps.common.swagger import SwaggerPage
from tradepilot_apps.companies.serializers.request.get.identity import GetCompanyIdentitySerializer
from tradepilot_apps.companies.serializers.response.get.identity import CompanyIdentityResponseSerializer
from tradepilot_apps.companies.views.identity import IdentityView


class IdentityViewController:
    @staticmethod
    @extend_schema(
        summary="Get a company's identity and group links",
        description="The company page's identity block, read-only: the legal entity a person confirmed with its parents and "
        "subsidiaries (nothing is taken from unconfirmed candidates, only counted), other names and brands, parent, subsidiary, "
        "brand and duplicate links to other companies, companies merged into this one, and up to ten possible duplicates (same "
        "website, or same name and country) with the full count. A company that was merged away answers with `mergedInto` and "
        "empty lists. Names and links resting only on RESTRICTED sources are left out.",
        parameters=[OpenApiParameter(name="company_id", description="Company id", required=True, type=OpenApiTypes.INT,
                                     location=OpenApiParameter.QUERY)],
        responses=SwaggerPage.response(description="The identity block", response=CompanyIdentityResponseSerializer),
    )
    @api_view(["GET"])
    @permission_classes([IsAuthenticated])
    @SerializerValidations(serializer=GetCompanyIdentitySerializer).validate
    def get(request: Request) -> Response:
        return IdentityView().get_extract(params=request.params)
