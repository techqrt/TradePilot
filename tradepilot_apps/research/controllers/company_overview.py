from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

from tradepilot_apps.common.serializer_validations import SerializerValidations
from tradepilot_apps.common.swagger import SwaggerPage
from tradepilot_apps.research.serializers.request.get.company_overview import GetCompanyOverviewSerializer
from tradepilot_apps.research.serializers.response.get.company_overview import BriefResponseSerializer, CoverageResponseSerializer
from tradepilot_apps.research.views.company_overview import CompanyOverviewView

COMPANY = OpenApiParameter(name="company_id", description="Company id", required=True, type=OpenApiTypes.INT, location=OpenApiParameter.QUERY)


class CompanyOverviewViewController:
    @staticmethod
    @extend_schema(
        summary="Get a company's opportunity brief",
        description="The company page's opportunity brief, assembled from stored data only (no model is called): key profile "
        "facts with their status and confidence, the latest score, the newest run's product recommendations, open "
        "suggestions, key contacts (the five most relevant: buying role, then seniority, then influence; name, title and buying "
        "role only; people marked do-not-contact are left out), and the "
        "number of open conflicts and gaps. Recommendations carry `label: Recommendation` and are never buyer intent. "
        "Claims from RESTRICTED sources are not counted. Read-only.",
        parameters=[COMPANY],
        responses=SwaggerPage.response(description="The brief", response=BriefResponseSerializer),
    )
    @api_view(["GET"])
    @permission_classes([IsAuthenticated])
    @SerializerValidations(serializer=GetCompanyOverviewSerializer).validate
    def brief(request: Request) -> Response:
        return CompanyOverviewView().brief_extract(params=request.params)

    @staticmethod
    @extend_schema(
        summary="Get a company's source coverage",
        description="Which source layers (registries, trade data, GLEIF, Apollo, company website, directories, LinkedIn, "
        "retailers, trade fairs, news and hiring, social, entered by people) have current evidence for the company, with "
        "claim and field counts; the fields whose evidence comes from fewer source categories than the dictionary asks for; "
        "and the open gaps by reason. `NOT_FOUND` means nothing is stored, not that it was checked and found empty. "
        "Claims from RESTRICTED sources are not counted. Read-only.",
        parameters=[COMPANY],
        responses=SwaggerPage.response(description="The coverage", response=CoverageResponseSerializer),
    )
    @api_view(["GET"])
    @permission_classes([IsAuthenticated])
    @SerializerValidations(serializer=GetCompanyOverviewSerializer).validate
    def coverage(request: Request) -> Response:
        return CompanyOverviewView().coverage_extract(params=request.params)
